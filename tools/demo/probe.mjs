// 探路：逐页打开控制台，记录每页看得见的控件和截图，用来写正式的录制脚本。
// 用法：node tools/demo/probe.mjs <控制台网址（带 t=令牌）> <输出目录>
import { CDP, Demo, sleep } from "./cdp.mjs";
import { writeFileSync } from "node:fs";
import { join } from "node:path";

const [url, out] = process.argv.slice(2);
const cdp = await CDP.connect(9222);
const d = new Demo(cdp, out);
await d.init(url);
await d.waitFor("document.querySelector('#mainNav')", 20000);
await sleep(2000);
const tabs = (process.env.PROBE_TABS || "home notebook data method cc sim cases analysis alarm msa project paper report flow").split(/\s+/);
for (const tab of tabs) {
  await d.eval(`(() => { const b = document.querySelector('#mainNav button[data-tab="${tab}"]'); if (b) b.click(); })()`);
  await sleep(2500);
  await d.helpers();
  await d.dumpControls(tab);
  const h = await d.eval(`(() => { const m = document.querySelector('#main'); return {sh: m.scrollHeight, ch: m.clientHeight, wh: document.documentElement.scrollHeight}; })()`);
  d.log(tab, JSON.stringify(h));
  for (let k = 1; k < 4 && k * 900 < h.sh; k++) {
    await d.eval(`document.querySelector('#main').scrollTop = ${k * 900}; window.scrollTo(0, ${k * 900});`);
    await sleep(600);
    await d.dumpControls(`${tab}-s${k}`);
  }
  await d.eval(`document.querySelector('#main').scrollTop = 0; window.scrollTo(0, 0);`);
  const txt = await d.eval(`(document.querySelector('.tab:not(.hidden)') || document.body).innerText.slice(0, 6000)`);
  writeFileSync(join(out, "dumps", `text-${tab}.txt`), txt || "");
}
d.log("探路完成");
process.exit(0);
