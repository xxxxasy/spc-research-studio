// 逐页在真实 Chrome 里打开控制台、点按钮、截图，并检查版面问题（横向溢出、文字被截断、控件互相遮挡、图不在第一屏）。
// 用法：node tools/uishots/shots.mjs <控制台网址（带 t=令牌）> <输出目录> [场景名,场景名…]
// 只用内置数据；不填密钥、不联网。场景在 scenes.mjs。
import { writeFileSync, mkdirSync, appendFileSync } from "node:fs";
import { join } from "node:path";
import { CDP, sleep } from "../demo/cdp.mjs";
import { SCENES } from "./scenes.mjs";
import { AUDIT } from "./audit.mjs";

const [url, out, only, port = "9222", shard = "0/1"] = process.argv.slice(2);   // shard = 第几份/共几份：场景分给几个 Chrome 同时跑
const [shardI, shardN] = shard.split("/").map(Number);
mkdirSync(out, { recursive: true });
const cdp = await CDP.connect(+port);
const logf = join(out, `log-${shardI}.txt`);
const log = (...a) => { const s = a.join(" "); console.log(s); appendFileSync(logf, s + "\n"); };
const report = [];
let errors = [];
await cdp.send("Page.enable"); await cdp.send("Runtime.enable");
cdp.on("Runtime.exceptionThrown", (p) => { const t = (p.exceptionDetails.exception || {}).description || p.exceptionDetails.text; errors.push(t); log("页面异常", t); });
cdp.on("Runtime.consoleAPICalled", (p) => { if (p.type === "error") { const t = p.args.map(a => a.value || a.description || "").join(" "); errors.push("console.error " + t); log("console.error", t); } });
cdp.on("Page.javascriptDialogOpening", (p) => { log("对话框", p.type, p.message); cdp.send("Page.handleJavaScriptDialog", { accept: true }).catch(() => {}); });
await cdp.send("Page.addScriptToEvaluateOnNewDocument", { source:
  "try{localStorage.setItem('spc-tour-done','true');localStorage.setItem('spc-guide-seen',JSON.stringify({data:true,method:true,sim:true,empirical:true,export:true}));}catch(e){}" });

const p = {
  log, sleep,
  async eval(expr) {
    const r = await cdp.send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error("页面脚本出错：" + ((r.exceptionDetails.exception || {}).description || r.exceptionDetails.text));
    return r.result.value;
  },
  async waitFor(expr, timeout = 20000) {
    const end = Date.now() + timeout;
    while (Date.now() < end) { try { if (await p.eval(`!!(${expr})`)) return true; } catch (e) { /* 载入中 */ } await sleep(200); }
    log("等不到", expr); report.push({ scene: p.scene, issue: "timeout", detail: expr }); return false;
  },
  async size(w, h = 900) { p.w = w; p.h = h; await cdp.send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 1, mobile: false }); await sleep(250); },
  async goto(u) { await cdp.send("Page.navigate", { url: u }); await p.waitFor("document.readyState === 'complete' && document.querySelector('#mainNav')", 30000); await sleep(900); },
  async tab(name) { await p.eval(`goPage(${JSON.stringify(name)})`); await sleep(700); },
  // 真实鼠标点击：先滚到看得见，再检查这个位置最上面的元素就是它（被挡住算问题）
  async click(sel, { text, force } = {}) {
    const q = `(() => { const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== "hidden"; };
      const e = [...document.querySelectorAll(${JSON.stringify(sel)})].filter(vis).find(e => ${text ? `e.textContent.includes(${JSON.stringify(text)})` : "true"}); if (!e) return null;
      e.scrollIntoView({ block: "center", behavior: "instant" }); const b = e.getBoundingClientRect(), x = b.left + b.width / 2, y = b.top + b.height / 2;
      const top = document.elementFromPoint(x, y); return { x, y, hit: !!top && (top === e || e.contains(top) || top.contains(e)), over: top ? top.tagName + "." + (top.className.baseVal ?? top.className) : "" }; })()`;
    let r = await p.eval(q); if (r) { await sleep(120); r = await p.eval(q); }
    if (!r) { log("没找到", sel, text || ""); report.push({ scene: p.scene, issue: "missing", detail: sel + " " + (text || "") }); return false; }
    if (!r.hit) { log("被挡住", sel, r.over); report.push({ scene: p.scene, issue: "covered", detail: sel + " ← " + r.over }); if (!force) return false; }
    await cdp.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: r.x, y: r.y });
    for (const type of ["mousePressed", "mouseReleased"]) await cdp.send("Input.dispatchMouseEvent", { type, x: r.x, y: r.y, button: "left", clickCount: 1 });
    await sleep(250); return true;
  },
  async drag(sel, frac) {   // 滑杆：拖到 frac（0–1）处
    const r = await p.eval(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (!e) return null; e.scrollIntoView({ block: "center", behavior: "instant" }); const b = e.getBoundingClientRect(); return { x: b.left, y: b.top + b.height / 2, w: b.width, v: e.value, f: (e.value - e.min) / (e.max - e.min) }; })()`);
    if (!r) { report.push({ scene: p.scene, issue: "missing", detail: sel }); return false; }
    const x0 = r.x + 8 + (r.w - 16) * r.f, x1 = r.x + 8 + (r.w - 16) * frac;
    await cdp.send("Input.dispatchMouseEvent", { type: "mousePressed", x: x0, y: r.y, button: "left", buttons: 1, clickCount: 1 });
    for (let k = 1; k <= 12; k++) await cdp.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: x0 + (x1 - x0) * k / 12, y: r.y, button: "left", buttons: 1 });
    await cdp.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: x1, y: r.y, button: "left", clickCount: 1 });
    await sleep(300);
    const v = await p.eval(`document.querySelector(${JSON.stringify(sel)}).value`); log("滑杆", sel, r.v, "→", v); return v !== r.v;
  },
  async hover(sel) {
    const r = await p.eval(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (!e) return null; const b = e.getBoundingClientRect(); return { x: b.left + b.width / 2, y: b.top + b.height / 2 }; })()`);
    if (r) { await cdp.send("Input.dispatchMouseEvent", { type: "mouseMoved", ...r }); await sleep(250); }
  },
  async key(k) { for (const type of ["keyDown", "keyUp"]) await cdp.send("Input.dispatchKeyEvent", { type, key: k, code: k }); await sleep(200); },
  async set(id, v) { return p.eval(`(() => { const e = document.getElementById(${JSON.stringify(id)}); if (!e) return "no " + ${JSON.stringify(id)}; if (e.type === "checkbox") e.checked = ${JSON.stringify(v)}; else e.value = ${JSON.stringify(v)}; e.dispatchEvent(new Event("input", { bubbles: true })); e.dispatchEvent(new Event("change", { bubbles: true })); return e.value; })()`); },
  async done(btn, timeout = 60000) { await sleep(150); const ok = await p.waitFor(`!document.getElementById(${JSON.stringify(btn)}).disabled`, timeout); await sleep(500); return ok; },
  async reload() { await cdp.send("Page.reload"); await sleep(400); await p.waitFor("document.readyState === 'complete' && document.querySelector('#mainNav')", 30000); await sleep(900); },
  async top() { await p.eval("window.scrollTo(0, 0)"); await sleep(150); },
  async theme(t) { await p.eval(`uxSetTheme(${JSON.stringify(t)})`); await sleep(250); },
  async lang(l) { await p.eval(`(typeof LANG !== "undefined" && LANG !== ${JSON.stringify(l)}) && document.getElementById("langBtn").click()`); await sleep(500); },
  // 截图：默认第一屏；full 时整页（最高 5000 像素）。每次截图都做一遍版面检查
  note(issue, detail) { log(issue, detail); report.push({ scene: p.scene, issue, detail }); },
  // 页面上看得见的红字报错，记进报告
  async errs(tab, name) { const e = await p.eval(`[...document.querySelectorAll("#tab-${tab} .msg.err, #tab-${tab} .rs-err")].filter(x => x.offsetParent && x.textContent.trim()).map(x => x.textContent.trim().slice(0, 160)).join(" | ")`); if (e) p.note("页面报错", name + "：" + e); },
  save(name, data, enc = "utf8") { writeFileSync(join(out, name), Buffer.from(data, enc)); log("存文件", name); },
  async shot(name, { full = false } = {}) {
    if (!p.keepScroll) await p.top();
    const o = { format: "png" };
    if (full) { const h = Math.min(5000, await p.eval("Math.max(document.documentElement.scrollHeight, innerHeight)")); o.clip = { x: 0, y: 0, width: p.w, height: h, scale: 1 }; o.captureBeyondViewport = true; }
    const r = await cdp.send("Page.captureScreenshot", o);
    writeFileSync(join(out, name + ".png"), Buffer.from(r.data, "base64"));
    try { (await p.eval(AUDIT)).forEach(x => report.push({ scene: p.scene, shot: name, width: p.w, ...x })); } catch (e) { log("检查出错", e.message); }
    log("截图", name);
  },
};
await p.size(1440);
await p.goto(url);
// “要自动检查更新吗？”先答不用，免得挡住页面；离线环境也查不了
await p.eval(`post("/api/update/settings", { auto: false })`).catch(() => {});
await p.goto(url);
const want = only ? only.split(",") : null;
const todo = Object.entries(SCENES).filter(([n]) => !want || want.includes(n)).filter((_, i) => i % shardN === shardI);
for (const [name, fn] of todo) {
  p.scene = name; errors = [];
  log("==", name);
  try { await fn(p); } catch (e) { log("场景出错", name, e.message); report.push({ scene: name, issue: "crash", detail: e.message }); }
  errors.forEach(e => report.push({ scene: name, issue: "js-error", detail: String(e).slice(0, 400) }));
  await p.size(1440); await p.theme("light").catch(() => {}); await p.lang("zh").catch(() => {});
}
writeFileSync(join(out, `report-${shardI}.json`), JSON.stringify(report, null, 1));
log("完成，问题", report.length);
process.exit(0);
