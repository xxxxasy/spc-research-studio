"use strict";
// 使用指南页：显示 docs/使用手册.md（服务器 /api/guide/manual 提供原文），左边目录，右边正文。
// Markdown 只支持手册里用到的写法：标题、段落、列表（可嵌套）、粗体、斜体、行内代码、代码块、表格、引用、分隔线、链接。
// 全部用 DOM 节点拼出来（不把原文当 HTML 插入）。网址链接在新窗口打开，手册内的 #锚点 跳到对应标题。

const GUIDE = { loaded: false, loading: null, text: "", heads: [] };

function guideSlug(text, used) {
  let s = String(text).trim().toLowerCase().replace(/[\s]+/g, "-").replace(/[^\w一-鿿-]/g, "");
  if (!s) s = "section";
  let out = s, k = 2;
  while (used.has(out)) out = `${s}-${k++}`;
  used.add(out);
  return out;
}

// 行内：`代码`、**粗体**、*斜体*、[文字](链接)、<网址>、$公式$（mathtext.js 排成真正的上下标）
function guideInline(parent, text) {
  const re = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\[[^\]]+\]\([^)\s]+\))|(<https?:\/\/[^>\s]+>)|(\*[^*\s][^*]*\*)|(\$[^$\s][^$\n]*?\$)/g;
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) parent.append(document.createTextNode(text.slice(last, m.index)));
    const t = m[0];
    if (m[1]) parent.append(el("code", {}, t.slice(1, -1)));
    else if (m[2]) { const b = el("strong"); guideInline(b, t.slice(2, -2)); parent.append(b); }
    else if (m[3]) {
      const mm = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(t);
      parent.append(guideLink(mm[1], mm[2]));
    } else if (m[4]) parent.append(guideLink(t.slice(1, -1), t.slice(1, -1)));
    else if (m[5]) { const i = el("em"); guideInline(i, t.slice(1, -1)); parent.append(i); }
    else if (m[6]) {
      const s = el("span");
      if (typeof MathText !== "undefined") s.innerHTML = MathText.html(t); else s.textContent = t.slice(1, -1);
      parent.append(s);
    }
    last = m.index + t.length;
  }
  if (last < text.length) parent.append(document.createTextNode(text.slice(last)));
}
function guideLink(label, href) {
  if (/^https?:\/\//i.test(href)) {
    const a = el("a", { href, target: "_blank", rel: "noopener noreferrer" });
    guideInline(a, label);
    return a;
  }
  if (href.startsWith("#")) {
    const a = el("a", { href: "#guide", "data-anchor": href.slice(1) });
    guideInline(a, label);
    a.addEventListener("click", (e) => { e.preventDefault(); guideJump(href.slice(1)); });
    return a;
  }
  const s = el("span", { class: "guide-ref", title: href });   // 指向仓库里其他文件的链接：只显示文字
  guideInline(s, label);
  return s;
}

function guideTableRow(line) {
  let t = line.trim();
  if (t.startsWith("|")) t = t.slice(1);
  if (t.endsWith("|")) t = t.slice(0, -1);
  return t.split(/(?<!\\)\|/).map(c => c.trim().replace(/\\\|/g, "|"));
}

// 原文 → DOM；返回 {body, heads:[{level, text, id}]}
function guideRender(md) {
  const body = el("div", { class: "guide-body" });
  const heads = [], used = new Set();
  const lines = String(md || "").replace(/\r\n?/g, "\n").split("\n");
  let i = 0;
  const isBlank = (l) => !l || !l.trim();
  const listRe = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
  while (i < lines.length) {
    const line = lines[i];
    if (isBlank(line)) { i++; continue; }
    // 代码块
    if (/^\s*```/.test(line)) {
      const buf = []; i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) buf.push(lines[i++]);
      i++;
      body.append(el("pre", { class: "guide-code" }, buf.join("\n")));
      continue;
    }
    // 标题
    const h = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line);
    if (h) {
      const level = h[1].length, text = h[2];
      const id = "g-" + guideSlug(text, used);
      const node = el("h" + Math.min(6, level + 1), { id, class: "guide-h guide-h" + level });
      guideInline(node, text);
      body.append(node);
      heads.push({ level, text: node.textContent, id });
      i++; continue;
    }
    // 分隔线
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { body.append(el("hr")); i++; continue; }
    // 表格
    if (/^\s*\|/.test(line) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const head = guideTableRow(line); i += 2;
      const rows = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(guideTableRow(lines[i++]));
      const wrap = el("div", { class: "scroll guide-table" });
      const table = el("table"), thead = el("thead"), tr0 = el("tr");
      head.forEach(c => { const th = el("th"); guideInline(th, c); tr0.append(th); });
      thead.append(tr0); table.append(thead);
      const tb = el("tbody");
      rows.forEach(r => { const tr1 = el("tr"); head.forEach((_, k) => { const td = el("td"); guideInline(td, r[k] || ""); tr1.append(td); }); tb.append(tr1); });
      table.append(tb); wrap.append(table); body.append(wrap);
      continue;
    }
    // 引用
    if (/^\s*>/.test(line)) {
      const buf = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
      const q = el("blockquote", { class: "guide-quote" });
      q.append(guideRender(buf.join("\n")).body);
      body.append(q);
      continue;
    }
    // 列表（按缩进嵌套）
    if (listRe.test(line)) {
      const stack = [];   // [{indent, list, lastLi}]，外层在前
      let top = null;
      while (i < lines.length) {
        const l = lines[i];
        const m = listRe.exec(l);
        if (m) {
          const indent = m[1].replace(/\t/g, "    ").length, ordered = /\d/.test(m[2]);
          if (stack.length && indent <= stack[0].indent && ordered !== stack[0].ordered) break;   // 换了一种列表：另起一个
          while (stack.length > 1 && stack[stack.length - 1].indent > indent) stack.pop();
          let cur = stack[stack.length - 1];
          if (!cur || (indent > cur.indent && cur.lastLi)) {
            const list = el(ordered ? "ol" : "ul", { class: "guide-list" });
            if (ordered) { const n = parseInt(m[2], 10); if (n > 1) list.setAttribute("start", String(n)); }
            if (cur) cur.lastLi.append(list); else top = list;
            cur = { indent, ordered, list, lastLi: null };
            stack.push(cur);
          }
          const li = el("li");
          guideInline(li, m[3]);
          cur.list.append(li); cur.lastLi = li;
          i++;
        } else if (!isBlank(l) && /^\s{2,}\S/.test(l) && stack.length) {   // 列表项的续行
          const li = stack[stack.length - 1].lastLi;
          li.append(document.createTextNode(" ")); guideInline(li, l.trim());
          i++;
        } else if (isBlank(l) && i + 1 < lines.length && listRe.test(lines[i + 1])) {
          i++;
        } else break;
      }
      if (top) body.append(top);
      continue;
    }
    // 段落
    const buf = [];
    while (i < lines.length && !isBlank(lines[i]) && !/^(#{1,6})\s/.test(lines[i]) && !/^\s*```/.test(lines[i])
           && !listRe.test(lines[i]) && !/^\s*>/.test(lines[i]) && !(/^\s*\|/.test(lines[i]) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1]))) {
      buf.push(lines[i++].trim());
    }
    if (!buf.length) { i++; continue; }
    const p = el("p");
    guideInline(p, buf.join(" "));
    body.append(p);
  }
  return { body, heads };
}

function guideJump(id) {
  let t = document.getElementById(id);
  if (!t) {   // 手册里写的锚点是原标题：按标题文字找
    const want = decodeURIComponent(id).replace(/^g-/, "");
    t = [...document.querySelectorAll("#guideBox .guide-h")].find(h => h.id === "g-" + want || h.textContent.trim().toLowerCase().replace(/\s+/g, "-") === want.toLowerCase());
  }
  if (t) t.scrollIntoView({ behavior: "smooth", block: "start" });
}

function guideStyle() {
  if (document.getElementById("guideStyle")) return;
  const st = document.createElement("style"); st.id = "guideStyle";
  st.textContent = ".guide-wrap{display:grid;grid-template-columns:250px minmax(0,1fr);gap:18px;align-items:start}" +
    "@media (max-width:900px){.guide-wrap{grid-template-columns:1fr}.guide-toc{position:static!important;max-height:none!important}}" +
    ".guide-toc{position:sticky;top:12px;max-height:calc(100vh - 110px);overflow:auto;padding:12px 10px}" +
    ".guide-toc input{width:100%;margin-bottom:8px}.guide-toc a{display:block;padding:3px 6px;border-radius:0;color:inherit;text-decoration:none;font-size:13px;line-height:1.45}" +
    ".guide-toc a:hover{background:var(--soft)}.guide-toc a.l3{padding-left:20px;font-size:12.5px;color:var(--muted)}" +
    ".guide-body{padding:6px 24px 30px;line-height:1.75;font-size:14px}.guide-body h2.guide-h1{font-size:24px;margin:8px 0 12px}" +
    ".guide-body h3.guide-h2{font-size:19px;margin:26px 0 8px;padding-top:10px;border-top:1px solid var(--line)}" +
    ".guide-body h4{font-size:16px;margin:18px 0 6px}.guide-body code{background:var(--soft);padding:1px 5px;border-radius:0;font-size:.92em}" +
    ".guide-code{background:var(--surface-sunken);border:1px solid var(--line);border-radius:0;padding:10px 12px;overflow:auto;font-size:12.5px;line-height:1.5}" +
    ".guide-table table{border-collapse:collapse;margin:8px 0}.guide-table th,.guide-table td{border:1px solid var(--line);padding:5px 9px;text-align:left;vertical-align:top}" +
    ".guide-table th{background:var(--soft)}.guide-quote{border-left:4px solid var(--green);margin:8px 0;padding:2px 12px;background:var(--surface-subtle)}" +
    ".guide-list{margin:4px 0 8px 22px}.guide-list li{margin:2px 0}.guide-ref{border-bottom:1px dotted currentColor}";
  document.head.append(st);
}

function guideShowText(text) {
  const box = $("guideBox"); if (!box) return;
  guideStyle();
  box.innerHTML = "";
  const en = typeof LANG !== "undefined" && LANG === "en";
  const { body, heads } = guideRender(text);
  GUIDE.heads = heads;
  const wrap = el("div", { class: "guide-wrap" });
  const toc = el("nav", { class: "panel guide-toc", "aria-label": en ? "Contents" : "目录" });
  toc.append(el("b", {}, en ? "Contents" : "目录"));
  const q = el("input", { type: "search", placeholder: en ? "Filter headings" : "筛选标题", id: "guideFilter", "aria-label": en ? "Filter headings" : "筛选标题" });
  toc.append(q);
  const links = [];
  heads.filter(h => h.level === 2 || h.level === 3).forEach(h => {
    const a = el("a", { href: "#guide", class: "l" + h.level }, h.text);
    a.addEventListener("click", (e) => { e.preventDefault(); guideJump(h.id); });
    toc.append(a); links.push([a, h]);
  });
  q.addEventListener("input", () => {
    const v = q.value.trim().toLowerCase();
    links.forEach(([a, h]) => { a.style.display = !v || h.text.toLowerCase().includes(v) ? "" : "none"; });
  });
  const main = el("article", { class: "panel" });
  if (en) main.append(el("p", { class: "msg", id: "guideLangNote" }, GUIDE.lang === "en" ? "This is the English quick start. The full manual is available in Chinese only: switch the interface to Chinese to read it here." : "The user manual is written in Chinese. Section headings in the contents on the left jump to each part."));
  main.append(body);
  wrap.append(toc, main);
  box.append(wrap);
}

async function guideLoad(force) {
  const box = $("guideBox"); if (!box) return;
  if (GUIDE.loaded && !force) return;
  if (GUIDE.loading) return GUIDE.loading;
  box.innerHTML = "";
  box.append(el("p", { class: "small" }, "正在读取使用手册…"));
  GUIDE.loading = (async () => {
    try {
      const r = await post("/api/guide/manual", { lang: typeof LANG !== "undefined" && LANG === "en" ? "en" : "zh" });
      if (!r.found) {
        box.innerHTML = "";
        box.append(el("p", { class: "msg err" }, "没有找到使用手册（docs/使用手册.md）。可以先看“分步教程”页，或到项目的 docs 文件夹里打开它。"));
        return;
      }
      GUIDE.text = r.text; GUIDE.lang = r.lang || "zh"; GUIDE.loaded = true;
      guideShowText(r.text);
    } catch (e) {
      box.innerHTML = "";
      box.append(el("p", { class: "msg err" }, "读取使用手册失败：" + e.message));
    } finally { GUIDE.loading = null; }
  })();
  return GUIDE.loading;
}

if (typeof document !== "undefined" && typeof module === "undefined") {
  document.addEventListener("pageshown", (ev) => { if (ev.detail && ev.detail.name === "guide") guideLoad(); });
  document.addEventListener("langchange", () => { if (GUIDE.loaded) guideLoad(true); });
}
if (typeof module !== "undefined") module.exports = { guideRender, guideSlug, guideInline };
