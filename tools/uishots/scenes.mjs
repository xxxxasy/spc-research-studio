// 截图场景：每个场景自己进页面、点按钮、截图。旧界面和新界面用同一套场景（只碰两边都有的控件；新控件用 has 判断）。
const has = (p, sel) => p.eval(`!!document.querySelector(${JSON.stringify(sel)})`);
const samples = async (p) => { await p.eval("(async () => { if (typeof loadSampleData === 'function' && !DATASETS.length) await loadSampleData(); })()"); await p.sleep(600); };

export const SCENES = {
  async home(p) {
    await p.tab("home"); await p.sleep(1500); await p.shot("home-empty");
    await samples(p); await p.tab("data"); await p.tab("home"); await p.sleep(2500); if (await has(p, "#homePlate")) await p.waitFor("!!document.querySelector('#homePlate svg[data-plate=curves] path')", 30000);
    await p.shot("home"); await p.shot("home-full", { full: true });
    await p.theme("dark"); await p.shot("home-dark"); await p.theme("light");
    await p.lang("en"); await p.sleep(1500); await p.shot("home-en"); await p.lang("zh");
    for (const w of [1100, 800, 390]) { await p.size(w); await p.shot("home-w" + w); }
  },
  async cc(p) {
    await p.tab("cc"); await samples(p); await p.shot("cc-empty");
    await p.click("#ccRun"); await p.done("ccRun");
    await p.shot("cc-xbar"); await p.shot("cc-xbar-full", { full: true });
    await p.eval(`(() => { const s = document.getElementById("ccDs"); const o = [...s.options].find(o => /热流计|ZARR/i.test(o.textContent)); if (o) { s.value = o.value; s.dispatchEvent(new Event("change", { bubbles: true })); } })()`);
    await p.sleep(400); await p.set("ccChart", "imr"); await p.set("ccPhase1", "65"); await p.sleep(900);
    await p.eval("document.getElementById('ccRun').click()"); await p.done("ccRun");
    await p.shot("cc-imr"); await p.shot("cc-imr-full", { full: true });
    await p.theme("dark"); await p.shot("cc-imr-dark"); await p.theme("light");
    await p.lang("en"); await p.shot("cc-imr-en"); await p.lang("zh");
    for (const w of [1920, 1100, 390]) { await p.size(w, w === 1920 ? 1080 : 900); await p.shot("cc-imr-w" + w); }
  },
  // 其余页面：先截空页面（第一屏 + 整页），再点页面自己的“运行示例”或主要按钮，等结果出来再截；最后各截一张深色和窄窗口
  ...Object.fromEntries(Object.entries({
    data: null, causal: "causalGenBtn", method: null, nn: null, explain: null, knowledge: null, opt: "optRun", sim: "runArl", sweep: "swRun", analysis: "anRun", msa: "msaRun",
    alarm: "alRun", forecast: "fcRun", project: null, paper: null, report: null, diagram: null, flow: "flowRun", ai: null, notebook: null, profile: null, help: null, guide: null,
  }).map(([tab, run]) => ["p-" + tab, async (p) => {
    await samples(p); await p.tab(tab); await p.sleep(700);
    await p.shot(tab + "-empty"); await p.shot(tab + "-empty-full", { full: true });
    const ex = await has(p, `#tab-${tab} .explainer .actions button`);
    if (ex || (run && await has(p, "#" + run))) {
      if (ex) await p.click(`#tab-${tab} .explainer .actions button`); else await p.click("#" + run);
      await p.sleep(1200);
      if (run && await has(p, "#" + run)) await p.done(run, 120000); else await p.sleep(6000);
      await p.sleep(600);
      await p.shot(tab); await p.shot(tab + "-full", { full: true });
    }
    await p.theme("dark"); await p.shot(tab + "-dark"); await p.shot(tab + "-dark-full", { full: true }); await p.theme("light");
    await p.lang("en"); await p.sleep(400); await p.shot(tab + "-en"); await p.lang("zh");
    for (const w of [1100, 390]) { await p.size(w); await p.shot(tab + "-w" + w); }
  }])),
  async cases(p) {
    await samples(p); await p.tab("cases"); await p.sleep(1500); await p.shot("cases-empty"); await p.shot("cases-empty-full", { full: true });
    await p.click("#tab-cases .cs-card .actions button"); await p.sleep(5000);
    await p.shot("cases"); await p.shot("cases-full", { full: true });
    await p.theme("dark"); await p.shot("cases-dark-full", { full: true }); await p.theme("light");
    for (const w of [1100, 390]) { await p.size(w); await p.shot("cases-w" + w); }
  },
  // 浮层：命令面板、快捷键、图表样式菜单、导出菜单、问 AI、推荐下一步、导入文件、分析记录、放大图
  async overlays(p) {
    await samples(p); await p.tab("cc"); await p.click("#ccRun", { force: true }); await p.done("ccRun");
    const snap = async (name, open, close) => { await open(); await p.sleep(450); await p.shot("ov-" + name); await (close || (() => p.key("Escape")))(); await p.sleep(250); };
    await snap("palette", () => p.click("#uxSearchBtn"));
    await snap("keys", () => p.eval("uxShowKeys()"));
    await snap("style", () => p.click("#fsStyleBtn"));
    await snap("export", () => p.click("#ccOut .fs-expbtn"));
    await snap("zoom", () => p.click("#ccOut .figure svg"));
    await snap("help", () => p.click("#helpMenuBtn"));
    await snap("projmenu", () => p.click("#projMenuBtn"));
    await snap("log", () => p.click("#uxLogBtn"));
    await snap("dock", () => p.click("#dockFab"), () => p.click("#dockClose"));
    await snap("next", () => p.click("#nextBtn"), () => p.click("#nextClose"));
    await snap("setform", () => p.click("#ccOut .setbtn"), async () => {});
    await snap("chartpick", () => p.click(".uxpickcur"));
    await p.set("ccPhase1", "0"); await p.eval("document.getElementById('ccRun').click()"); await p.sleep(1200); await p.shot("ov-error");
    await p.tab("data"); await snap("import", () => p.click("#tab-data .dp-headops .primary"));
  },
  // 导出的报告：把控制图和能力分析的结果加入报告，存下 Word 和网页版，再把网页版画出来
  async reportdoc(p) {
    await samples(p); await p.tab("cc"); await p.click("#ccRun", { force: true }); await p.done("ccRun"); await p.sleep(800);
    await p.eval("addToReport('ccOut')");
    await p.tab("analysis"); await p.sleep(600); await p.eval("document.getElementById('anRun').click()"); await p.sleep(1200); await p.done("anRun"); await p.sleep(800);
    await p.eval("addToReport('anOut')");
    await p.tab("report"); await p.sleep(600); await p.shot("report-items"); await p.shot("report-items-full", { full: true });
    const b64 = await p.eval(`(async () => { const items = []; for (const it of REPORT.items) { const blocks = []; for (const b of it.blocks) blocks.push(b.type === "figure" ? { type: "figure", title: b.title, png: bytesToB64(await svgPng(b.svg)), width_cm: repWidth() } : b); items.push({ title: it.title, page: it.page, time: it.time, note: it.note, blocks, config: it.config }); } return (await post("/api/report/docx", { report: { ...repMeta(), items } })).base64; })()`);
    if (b64) p.save("report.docx", b64, "base64");
    const html = await p.eval("reportHtml()"); p.save("report.html", html);
    await p.eval("(() => { const d = new DOMParser().parseFromString(reportHtml(), 'text/html'); document.head.replaceChildren(...d.head.children); document.body.replaceWith(d.body); })()");
    await p.sleep(500); await p.shot("report-html-full", { full: true });
  },
  async cmp(p) {
    await p.tab("cmp"); await p.sleep(500); await p.shot("cmp-empty");
    await p.set("cmpDeltas", "0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3");
    await p.click("#cmpRun", { force: true }); await p.done("cmpRun", 180000);
    await p.shot("cmp"); await p.shot("cmp-full", { full: true });
    if (await has(p, "#cmpOut input[type=range]")) { await p.drag("#cmpOut input[type=range]", 0.75); await p.sleep(1500); await p.shot("cmp-slider"); }
    await p.theme("dark"); await p.shot("cmp-dark"); await p.theme("light");
    await p.lang("en"); await p.shot("cmp-en"); await p.lang("zh");
    for (const w of [1920, 1100, 390]) { await p.size(w, w === 1920 ? 1080 : 900); await p.shot("cmp-w" + w); }
  },
};
