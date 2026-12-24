// 截图场景：每个场景自己进页面、点按钮、截图。旧界面和新界面用同一套场景（只碰两边都有的控件；新控件用 has 判断）。
const has = (p, sel) => p.eval(`!!document.querySelector(${JSON.stringify(sel)})`);
const samples = async (p) => { await p.eval("(async () => { if (typeof loadSampleData === 'function' && !DATASETS.length) await loadSampleData(); })()"); await p.sleep(600); };

export const SCENES = {
  async home(p) {
    await p.tab("home"); await p.sleep(1500); await p.shot("home-empty");
    await samples(p); await p.tab("data"); await p.tab("home"); await p.sleep(2500);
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
