// 极简的 Chrome DevTools Protocol 驱动：只用 Node 22 自带的 fetch 和 WebSocket，不依赖任何 npm 包。
// 提供：连接页面、执行脚本、等待元素、带“假鼠标”和点击圆点的点击、逐字输入、字幕条、按时间戳连续截帧。
import { writeFileSync, mkdirSync, appendFileSync } from "node:fs";
import { join } from "node:path";

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export class CDP {
  constructor(ws) {
    this.ws = ws; this.id = 0; this.pending = new Map(); this.handlers = new Map();
    ws.addEventListener("message", (ev) => {
      const msg = JSON.parse(typeof ev.data === "string" ? ev.data : Buffer.from(ev.data).toString());
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject, method } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(`${method}: ${msg.error.message}`)); else resolve(msg.result);
      } else if (msg.method) {
        (this.handlers.get(msg.method) || []).forEach((h) => h(msg.params));
      }
    });
  }
  static async connect(port = 9222) {
    let targets = [];
    for (let i = 0; i < 60; i++) {
      try { targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json(); if (targets.some((t) => t.type === "page")) break; }
      catch (e) { /* Chrome 还没起来 */ }
      await sleep(500);
    }
    const page = targets.find((t) => t.type === "page");
    if (!page) throw new Error("找不到 Chrome 页面");
    const ws = new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((res, rej) => { ws.addEventListener("open", res, { once: true }); ws.addEventListener("error", rej, { once: true }); });
    return new CDP(ws);
  }
  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject, method });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  on(method, fn) { if (!this.handlers.has(method)) this.handlers.set(method, []); this.handlers.get(method).push(fn); }
}

// 页面里用到的辅助函数（字幕条、假鼠标、点击圆点、按文字找元素）
const PAGE_HELPERS = `
(() => {
  if (window.__demo) return;
  const st = document.createElement('style');
  st.textContent = \`
  #demoCaption{position:fixed;left:50%;bottom:22px;transform:translateX(-50%);z-index:2147483646;width:max-content;max-width:min(1360px,90vw);box-sizing:border-box;
    background:rgba(17,24,39,.88);color:#fff;font:500 22px/1.5 "Noto Sans CJK SC","Noto Sans SC","WenQuanYi Zen Hei",sans-serif;
    padding:12px 26px;border-radius:12px;box-shadow:0 8px 28px rgba(0,0,0,.28);pointer-events:none;text-align:center;
    transition:opacity .35s ease;letter-spacing:.3px}
  #demoCaption .step{display:inline-block;background:#2563eb;color:#fff;border-radius:8px;padding:0 10px;margin-right:12px;font-size:19px}
  #demoCursor{position:fixed;left:0;top:0;width:22px;height:22px;z-index:2147483647;pointer-events:none;transition:none}
  #demoCursor svg{filter:drop-shadow(0 2px 3px rgba(0,0,0,.35))}
  .demoDot{position:fixed;width:16px;height:16px;margin:-8px 0 0 -8px;border-radius:50%;background:rgba(239,68,68,.55);
    border:3px solid rgba(239,68,68,.95);z-index:2147483645;pointer-events:none;animation:demoPulse .9s ease-out forwards}
  @keyframes demoPulse{0%{transform:scale(.6);opacity:1}70%{transform:scale(2.6);opacity:.55}100%{transform:scale(3.2);opacity:0}}
  .demoHi{outline:3px solid rgba(37,99,235,.85)!important;outline-offset:3px!important;border-radius:6px;transition:outline-color .3s}
  \`;
  document.documentElement.appendChild(st);
  const cap = document.createElement('div'); cap.id = 'demoCaption'; cap.style.opacity = '0';
  const cur = document.createElement('div'); cur.id = 'demoCursor';
  cur.innerHTML = '<svg width="22" height="22" viewBox="0 0 22 22"><path d="M3 2 L3 18 L7.5 14 L10.5 20.5 L13.2 19.3 L10.3 12.9 L16.5 12.9 Z" fill="#111" stroke="#fff" stroke-width="1.4"/></svg>';
  document.documentElement.appendChild(cap); document.documentElement.appendChild(cur);
  const vis = (e) => { if (!e) return false; const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && !e.closest('.hidden'); };
  window.__demo = {
    caption(step, text) { cap.innerHTML = ''; if (step) { const b = document.createElement('span'); b.className = 'step'; b.textContent = step; cap.appendChild(b); }
      cap.appendChild(document.createTextNode(text)); cap.style.opacity = text ? '1' : '0'; },
    cursor(x, y) { cur.style.transform = 'translate(' + (x - 3) + 'px,' + (y - 2) + 'px)'; },
    dot(x, y) { const d = document.createElement('div'); d.className = 'demoDot'; d.style.left = x + 'px'; d.style.top = y + 'px';
      document.documentElement.appendChild(d); setTimeout(() => d.remove(), 1000); },
    vis,
    // sel：CSS 选择器；可选 text：元素文字包含它（取第一个看得见的）
    find(sel, text, exact) {
      const all = [...document.querySelectorAll(sel)].filter(vis);
      if (text == null) return all[0] || null;
      const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
      return all.find((e) => exact ? norm(e.textContent) === text : norm(e.textContent).includes(text)) || null;
    },
  };
})();
`;

export class Demo {
  constructor(cdp, outDir, opts = {}) {
    this.cdp = cdp; this.out = outDir; this.width = opts.width || 1600; this.height = opts.height || 1000;
    this.mouse = { x: this.width / 2, y: this.height / 2 };
    this.frames = []; this.capturing = false; this.t0 = Date.now(); this.shotNo = 0; this.events = [];
    this.stepLabel = ""; this.fps = opts.fps || 5; this.quality = opts.quality || 70;
    mkdirSync(join(outDir, "frames"), { recursive: true }); mkdirSync(join(outDir, "shots"), { recursive: true });
    this.logFile = join(outDir, "log.txt");
  }
  log(...a) { const s = `[${((Date.now() - this.t0) / 1000).toFixed(1)}s] ${a.join(" ")}`; console.log(s); appendFileSync(this.logFile, s + "\n"); }
  mark(kind, extra = {}) { this.events.push({ t: (Date.now() - this.t0) / 1000, kind, ...extra }); }

  async init(url) {
    const c = this.cdp;
    await c.send("Page.enable"); await c.send("Runtime.enable");
    await c.send("Emulation.setDeviceMetricsOverride", { width: this.width, height: this.height, deviceScaleFactor: 1, mobile: false });
    mkdirSync(join(this.out, "downloads"), { recursive: true });
    await c.send("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: join(this.out, "downloads"), eventsEnabled: true })
      .catch(async (e) => { this.log("Browser.setDownloadBehavior 不可用，改用 Page 版", e.message);
        await c.send("Page.setDownloadBehavior", { behavior: "allow", downloadPath: join(this.out, "downloads") }).catch((e2) => this.log("下载设置失败", e2.message)); });
    c.on("Browser.downloadWillBegin", (p) => this.log("开始下载", p.suggestedFilename));
    c.on("Browser.downloadProgress", (p) => { if (p.state === "completed") this.log("下载完成", p.guid); });
    c.on("Runtime.exceptionThrown", (p) => this.log("页面异常", (p.exceptionDetails.exception || {}).description || p.exceptionDetails.text));
    c.on("Page.javascriptDialogOpening", async (p) => { this.log("对话框", p.type, p.message); await c.send("Page.handleJavaScriptDialog", { accept: true }).catch(() => {}); });
    await c.send("Page.addScriptToEvaluateOnNewDocument", { source:
      "try{localStorage.setItem('spc-tour-done','true');localStorage.setItem('spc-guide-seen',JSON.stringify({data:true,method:true,sim:true,empirical:true,export:true}));}catch(e){}" });
    await this.goto(url);
  }
  async goto(url) {
    await this.cdp.send("Page.navigate", { url });
    await this.waitFor("document.readyState === 'complete'", 30000);
    await sleep(1500);
    await this.helpers();
  }
  async helpers() { await this.eval(PAGE_HELPERS); await this.eval(`__demo.cursor(${this.mouse.x},${this.mouse.y})`); }

  async eval(expr, { awaitPromise = true } = {}) {
    const r = await this.cdp.send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise });
    if (r.exceptionDetails) throw new Error("页面脚本出错：" + ((r.exceptionDetails.exception || {}).description || r.exceptionDetails.text));
    return r.result.value;
  }
  async waitFor(expr, timeout = 15000, every = 250) {
    const end = Date.now() + timeout;
    while (Date.now() < end) {
      try { if (await this.eval(`!!(${expr})`)) return true; } catch (e) { /* 页面还在载入 */ }
      await sleep(every);
    }
    return false;
  }

  // ------------------------------------------------------------ 采帧
  startCapture() {
    if (this.capturing) return;
    this.capturing = true; this.captureT0 = Date.now();
    const loop = async () => {
      const interval = 1000 / this.fps;
      while (this.capturing) {
        const t = Date.now();
        try {
          const r = await this.cdp.send("Page.captureScreenshot", { format: "jpeg", quality: this.quality });
          const n = this.frames.length;
          const name = `f${String(n).padStart(6, "0")}.jpg`;
          writeFileSync(join(this.out, "frames", name), Buffer.from(r.data, "base64"));
          this.frames.push({ file: name, t: (t - this.captureT0) / 1000 });
        } catch (e) { /* 页面跳转时截不到，跳过这一帧 */ }
        const left = interval - (Date.now() - t);
        if (left > 0) await sleep(left);
      }
    };
    this.captureDone = loop();
  }
  async stopCapture() {
    this.capturing = false; await this.captureDone;
    writeFileSync(join(this.out, "frames.json"), JSON.stringify({ fps: this.fps, frames: this.frames }, null, 0));
    writeFileSync(join(this.out, "events.json"), JSON.stringify(this.events, null, 1));
  }
  videoTime() { return this.captureT0 ? (Date.now() - this.captureT0) / 1000 : 0; }

  // ------------------------------------------------------------ 字幕、截图
  async caption(step, text, hold = 0) {
    await this.helpers();
    await this.eval(`__demo.caption(${JSON.stringify(step || "")}, ${JSON.stringify(text || "")})`);
    this.mark("caption", { step, text, vt: this.videoTime() });
    this.log("字幕", step, text);
    if (hold) await sleep(hold);
  }
  async shot(name) {
    this.shotNo++;
    const file = `${String(this.shotNo).padStart(2, "0")}-${name}.png`;
    try {
      const r = await this.cdp.send("Page.captureScreenshot", { format: "png" });
      writeFileSync(join(this.out, "shots", file), Buffer.from(r.data, "base64"));
      this.mark("shot", { file, vt: this.videoTime() });
      this.log("截图", file);
    } catch (e) { this.log("截图失败", file, e.message); }
  }

  // ------------------------------------------------------------ 定位与鼠标
  // 返回元素中心坐标（先滚动到可见）；target = {sel, text, exact} 或 CSS 字符串
  async locate(target, timeout = 10000) {
    const t = typeof target === "string" ? { sel: target } : target;
    const q = `__demo.find(${JSON.stringify(t.sel)}, ${JSON.stringify(t.text ?? null)}, ${!!t.exact})`;
    const end = Date.now() + timeout;
    while (Date.now() < end) {
      await this.helpers();
      const r = await this.eval(`(() => { const e = ${q}; if (!e) return null;
        e.scrollIntoView({block: 'center', inline: 'nearest', behavior: 'instant'});
        const b = e.getBoundingClientRect(); return {x: b.left + b.width / 2, y: b.top + b.height / 2, w: b.width, h: b.height}; })()`).catch(() => null);
      if (r) { await sleep(250);
        const r2 = await this.eval(`(() => { const e = ${q}; if (!e) return null; const b = e.getBoundingClientRect(); return {x: b.left + b.width / 2, y: b.top + b.height / 2}; })()`).catch(() => null);
        return r2 || r; }
      await sleep(300);
    }
    return null;
  }
  async moveTo(x, y, ms = 600) {
    const steps = Math.max(6, Math.round(ms / 30)); const x0 = this.mouse.x, y0 = this.mouse.y;
    for (let i = 1; i <= steps; i++) {
      const k = i / steps, e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      const xi = x0 + (x - x0) * e, yi = y0 + (y - y0) * e;
      await this.eval(`__demo.cursor(${xi},${yi})`).catch(() => {});
      await this.cdp.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: xi, y: yi }).catch(() => {});
      await sleep(ms / steps);
    }
    this.mouse = { x, y };
  }
  async click(target, { hold = 500, timeout = 10000, optional = false, label } = {}) {
    const p = await this.locate(target, timeout);
    const desc = label || JSON.stringify(target);
    if (!p) { this.log(optional ? "（可选）没找到" : "没找到", desc); if (!optional) await this.dumpControls("missing"); return false; }
    await this.moveTo(p.x, p.y);
    await this.eval(`__demo.dot(${p.x},${p.y})`).catch(() => {});
    await this.cdp.send("Input.dispatchMouseEvent", { type: "mousePressed", x: p.x, y: p.y, button: "left", clickCount: 1 });
    await sleep(60);
    await this.cdp.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: p.x, y: p.y, button: "left", clickCount: 1 });
    this.log("点击", desc);
    await sleep(hold);
    return true;
  }
  // 输入框：点一下、全选清空、逐字输入
  async type(target, text, { delay = 45, clear = true } = {}) {
    if (!(await this.click(target, { hold: 200 }))) return false;
    if (clear) {
      const t = typeof target === "string" ? { sel: target } : target;
      await this.eval(`(() => { const e = __demo.find(${JSON.stringify(t.sel)}, ${JSON.stringify(t.text ?? null)}); if (e) { e.focus(); e.value = ''; e.dispatchEvent(new Event('input', {bubbles: true})); } })()`);
    }
    for (const ch of [...String(text)]) { await this.cdp.send("Input.insertText", { text: ch }); await sleep(delay); }
    // 让页面收到 change
    const t = typeof target === "string" ? { sel: target } : target;
    await this.eval(`(() => { const e = __demo.find(${JSON.stringify(t.sel)}, ${JSON.stringify(t.text ?? null)}); if (e) e.dispatchEvent(new Event('change', {bubbles: true})); })()`).catch(() => {});
    this.log("输入", JSON.stringify(target), text.length > 60 ? text.slice(0, 60) + "…" : text);
    return true;
  }
  // 下拉框：把鼠标移过去点一下（视觉），再用脚本选值并触发 change；value 可以是选项值或选项文字的一部分
  async select(target, value, { hold = 500 } = {}) {
    const p = await this.locate(target);
    if (!p) { this.log("没找到下拉框", JSON.stringify(target)); await this.dumpControls("missing-select"); return false; }
    await this.moveTo(p.x, p.y); await this.eval(`__demo.dot(${p.x},${p.y})`).catch(() => {});
    const t = typeof target === "string" ? { sel: target } : target;
    const ok = await this.eval(`(() => { const e = __demo.find(${JSON.stringify(t.sel)}, ${JSON.stringify(t.text ?? null)}); if (!e) return 'no';
      const v = ${JSON.stringify(String(value))};
      const o = [...e.options].find(o => o.value === v) || [...e.options].find(o => o.textContent.includes(v));
      if (!o) return 'options: ' + [...e.options].map(o => o.value + '=' + o.textContent.trim()).join(' | ');
      e.value = o.value; e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); return 'ok:' + o.textContent.trim(); })()`);
    this.log("选择", JSON.stringify(target), value, "→", ok);
    await sleep(hold);
    return String(ok).startsWith("ok");
  }
  async scrollTo(target, block = "start") {
    const t = typeof target === "string" ? { sel: target } : target;
    await this.eval(`(() => { const e = __demo.find(${JSON.stringify(t.sel)}, ${JSON.stringify(t.text ?? null)}); if (e) e.scrollIntoView({block: '${block}', behavior: 'smooth'}); return !!e; })()`).catch(() => false);
    await sleep(900);
  }
  // 慢慢往下滚动 px 像素（主内容区或窗口）
  async scrollBy(px, ms = 1500, sel = "#main") {
    const steps = Math.max(10, Math.round(ms / 40));
    for (let i = 0; i < steps; i++) {
      await this.eval(`(() => { const m = document.querySelector(${JSON.stringify(sel)}); const tgt = (m && m.scrollHeight > m.clientHeight + 4) ? m : (document.scrollingElement || document.documentElement); tgt.scrollBy(0, ${px / steps}); })()`).catch(() => {});
      await sleep(ms / steps);
    }
  }
  async highlight(target, ms = 1500) {
    const t = typeof target === "string" ? { sel: target } : target;
    await this.eval(`(() => { const e = __demo.find(${JSON.stringify(t.sel)}, ${JSON.stringify(t.text ?? null)}); if (!e) return; e.classList.add('demoHi'); setTimeout(() => e.classList.remove('demoHi'), ${ms}); })()`).catch(() => {});
  }

  // 调试：列出页面上看得见的控件，写进日志目录
  async dumpControls(tag) {
    try {
      const j = await this.eval(`(() => { const out = []; const v = __demo.vis;
        document.querySelectorAll('button,input,select,textarea,a[href],[role=button],summary,label').forEach(e => { if (!v(e)) return;
          const b = e.getBoundingClientRect();
          out.push({tag: e.tagName.toLowerCase(), id: e.id || undefined, cls: (e.className && e.className.baseVal === undefined) ? String(e.className).slice(0, 60) : undefined,
            type: e.type || undefined, text: (e.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 80) || undefined,
            value: (e.value !== undefined && e.tagName !== 'BUTTON') ? String(e.value).slice(0, 60) : undefined,
            ph: e.placeholder || undefined, opts: e.tagName === 'SELECT' ? [...e.options].slice(0, 40).map(o => o.value + '=' + o.textContent.trim().slice(0, 40)) : undefined,
            y: Math.round(b.top) }); });
        return {url: location.href, tab: (document.querySelector('.tab:not(.hidden)') || {}).id, controls: out}; })()`);
      this.dumpNo = (this.dumpNo || 0) + 1;
      mkdirSync(join(this.out, "dumps"), { recursive: true });
      writeFileSync(join(this.out, "dumps", `${String(this.dumpNo).padStart(3, "0")}-${tag}.json`), JSON.stringify(j, null, 1));
      const r = await this.cdp.send("Page.captureScreenshot", { format: "jpeg", quality: 60 });
      writeFileSync(join(this.out, "dumps", `${String(this.dumpNo).padStart(3, "0")}-${tag}.jpg`), Buffer.from(r.data, "base64"));
    } catch (e) { this.log("dump 失败", e.message); }
  }
  async text(sel) { return this.eval(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); return e ? e.innerText : null; })()`).catch(() => null); }
}
