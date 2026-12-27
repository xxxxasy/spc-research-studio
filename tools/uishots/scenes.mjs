// 截图场景：每个场景自己进页面、点按钮、截图。旧界面和新界面用同一套场景（只碰两边都有的控件；新控件用 has 判断）。
const has = (p, sel) => p.eval(`!!document.querySelector(${JSON.stringify(sel)})`);
const samples = async (p) => { await p.eval("(async () => { if (typeof loadSampleData === 'function' && !DATASETS.length) await loadSampleData(); })()"); await p.sleep(600); };

async function kinds(p, tab, sel, btn, out, only) {
  await samples(p); await p.tab(tab); await p.sleep(500);
  const all = JSON.parse(await p.eval(`JSON.stringify([...document.getElementById(${JSON.stringify(sel)}).options].map(o => o.value))`));
  for (const k of (only ? all.filter(v => only.includes(v)) : all)) {
    await p.set(sel, k); await p.sleep(700);
    await p.eval(`document.getElementById(${JSON.stringify(btn)}).click()`); await p.sleep(700); await p.done(btn, 90000); await p.sleep(500);
    await p.errs(tab, k); await p.shot(`k-${tab}-${k}-full`, { full: true });
  }
}
// 每页都做的通用检查（和功能清单里的“通用测试”一致）：1000、760 两种宽度各截一张；切到英文后还剩哪些中文；切回来；刷新后停在哪一页、结果怎么说
async function common(p, tab) {
  for (const w of [1000, 760]) { await p.size(w); await p.shot(tab + "-c" + w); }
  await p.size(1440); await p.lang("en"); await p.sleep(900);
  const cjk = `(() => { const box = document.getElementById("tab-${tab}"), seen = new Set(); if (!box) return "[]";
    const w = document.createTreeWalker(box, NodeFilter.SHOW_TEXT); let n;
    while ((n = w.nextNode())) { const e = n.parentElement, t = n.textContent.trim(); if (!/[\\u4e00-\\u9fff]/.test(t) || !e || e.closest("script,style,textarea,pre,code,option") || !e.getClientRects().length) continue; seen.add(t.slice(0, 600)); }
    return JSON.stringify([...seen]); })()`;
  const left = JSON.parse(await p.eval(cjk)); p.note("英文下还剩中文", tab + "：" + left.length + " 处 " + left.slice(0, 40).map(x => x.slice(0, 60)).join(" ¦ ")); p.save("zh-left-" + tab + ".json", JSON.stringify(left, null, 1));
  await p.shot(tab + "-enfull-full", { full: true });
  await p.lang("zh"); await p.sleep(500);
  await p.reload(); await p.sleep(1500);
  const st = await p.eval(`JSON.stringify({ 页: (document.querySelector(".tabpane.active, main section.active") || {}).id || "", 可见: !!(document.getElementById("tab-${tab}") && document.getElementById("tab-${tab}").offsetParent), 数据: DATASETS.length })`);
  p.note("刷新后", tab + "：" + st); await p.shot(tab + "-reload");
}
export const SCENES = {
  // 12-27 这一批：第一次打开是空的、固定首页、当前项目、侧栏默认收起、密码锁、我的偏好、使用指南、仿真实验三项
  async b_home(p) {
    const W = async (n, ws) => { for (const w of ws) { await p.size(w); await p.sleep(500); await p.shot(n + "-w" + w); await p.shot(n + "-w" + w + "-full", { full: true }); } await p.size(1440); await p.sleep(400); };
    await p.sleep(2600); await p.shot("first-home"); await p.shot("first-home-full", { full: true });
    if (await has(p, "#homeDelta")) { await p.drag("#homeDelta", .16); await p.shot("first-home-small"); await p.drag("#homeDelta", 1); await p.shot("first-home-large"); await p.drag("#homeDelta", 0); await p.shot("first-home-zero"); await p.drag("#homeDelta", .5); }
    await p.theme("dark"); await p.shot("first-home-dark"); await p.theme("light");
    await p.lang("en"); await p.sleep(900); await p.shot("first-home-en"); await p.size(1360, 852); await p.shot("first-home-en-w1360"); await p.size(1440); await p.lang("zh");
    await p.size(1360, 852); await p.sleep(400); await p.shot("first-home-app"); await W("first-home", [1080, 960, 760, 390]);
    if (await has(p, "#tab-now")) { await p.tab("now"); await p.sleep(800); await p.shot("now-empty"); }
    await p.tab("data"); await p.sleep(700); await p.shot("first-data"); await p.theme("dark"); await p.shot("first-data-dark"); await p.theme("light");
    await p.tab("home"); if (await has(p, ".modidx")) { await p.click("#homeQuick button"); await p.sleep(4500); await p.shot("after-try"); await p.tab("home"); await p.shot("home-after-try"); }
    await samples(p);
    if (await has(p, "#tab-now")) { await p.tab("now"); await p.sleep(5000); await p.shot("now"); await p.shot("now-full", { full: true }); await p.theme("dark"); await p.shot("now-dark"); await p.theme("light"); await p.lang("en"); await p.sleep(3500); await p.shot("now-en"); await p.lang("zh"); await p.sleep(2500); await W("now", [960, 390]); }
  },
  async b_side(p) {
    await p.sleep(1200);
    for (const m of ["method", "sim", "tools"]) { await p.eval(`(() => { const e = document.querySelector('.navmod[data-mod=${m}]'); if (e && e.classList.contains("collapsed")) e.querySelector(".modhead").click(); })()`); await p.sleep(200); }
    await p.shot("side-open"); await p.reload(); await p.sleep(900); await p.shot("side-open-reload");
    for (const m of ["method", "sim", "tools"]) { await p.eval(`(() => { const e = document.querySelector('.navmod[data-mod=${m}]'); if (e && !e.classList.contains("collapsed")) e.querySelector(".modhead").click(); })()`); }
    for (const w of [[1360, 852], [1440, 900]]) { await p.size(...w); await p.tab("home"); await p.sleep(500); await p.click("#acctBtn"); await p.sleep(1600); const y = await p.eval("scrollY"); p.note("点左下角之后", w.join("x") + " scrollY=" + y + " 密码框 " + await p.eval("(() => { const e = document.querySelector('#acNew1'); return e && e.getClientRects().length ? Math.round(e.getBoundingClientRect().top) : '看不到'; })()"));
      p.keepScroll = true; await p.shot("lock-click-w" + w[0]); p.keepScroll = false; }
    await p.tab("profile"); await p.sleep(1200); await p.shot("profile"); await p.shot("profile-full", { full: true });
    await p.eval("document.querySelectorAll('#tab-profile details').forEach(d => { d.open = true; })"); await p.sleep(500); await p.shot("profile-more-full", { full: true }); await p.eval("document.querySelectorAll('#tab-profile details').forEach(d => { d.open = false; })");
    await p.theme("dark"); await p.shot("profile-dark"); await p.theme("light"); await p.lang("en"); await p.sleep(800); await p.shot("profile-en"); await p.shot("profile-en-full", { full: true }); await p.lang("zh");
    for (const w of [960, 760, 390]) { await p.size(w); await p.sleep(400); await p.shot("profile-w" + w); }
  },
  async b_tools(p) {
    for (const t of ["guide", "help", "notebook", "ai", "flow"]) {
      await p.tab(t); await p.sleep(1500); await p.shot("t-" + t); await p.shot("t-" + t + "-full", { full: true });
      await p.theme("dark"); await p.shot("t-" + t + "-dark"); await p.theme("light"); await p.lang("en"); await p.sleep(1200); await p.shot("t-" + t + "-en"); await p.lang("zh"); await p.sleep(900);
      for (const w of [760, 390]) { await p.size(w); await p.sleep(400); await p.shot("t-" + t + "-w" + w); } await p.size(1440); await p.sleep(300);
    }
  },
  async b_sim(p) {
    for (const t of ["sim", "sweep", "cmp"]) { await p.tab(t); await p.sleep(1000); await p.shot("s-" + t); await p.lang("en"); await p.sleep(700); await p.shot("s-" + t + "-en"); await p.lang("zh"); await p.size(960); await p.shot("s-" + t + "-w960"); await p.size(1440); }
    for (const t of ["cc", "analysis", "msa", "forecast", "alarm", "flow", "cases", "nn", "explain"]) { await p.tab(t); await p.sleep(900); await p.shot("e-" + t); await p.errs(t, t + " 空的"); }
    await p.tab("sim"); await p.click("#runPath"); await p.sleep(900); await p.done("runPath", 120000); await p.sleep(700); await p.shot("s-sim-result");
  },
  async home(p) {
    await p.tab("home"); await p.sleep(1500); await p.shot("home-empty");
    await samples(p); await p.tab("data"); await p.tab("home"); await p.sleep(2500); if (await has(p, "#homePlate")) await p.waitFor("!!document.querySelector('#homePlate svg[data-plate=curves] path')", 30000);
    await p.shot("home"); await p.shot("home-full", { full: true });
    await p.theme("dark"); await p.shot("home-dark"); await p.theme("light");
    await p.lang("en"); await p.sleep(1500); await p.shot("home-en"); await p.lang("zh");
    for (const w of [1100, 800, 390]) { await p.size(w); await p.shot("home-w" + w); }
    await common(p, "home");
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
    await common(p, "cc");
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
    await common(p, tab);
  }])),
  async cases(p) {
    await samples(p); await p.tab("cases"); await p.sleep(1500); await p.shot("cases-empty"); await p.shot("cases-empty-full", { full: true });
    await p.click("#tab-cases .cs-card .actions button"); await p.sleep(5000);
    await p.shot("cases"); await p.shot("cases-full", { full: true });
    await p.theme("dark"); await p.shot("cases-dark-full", { full: true }); await p.theme("light");
    for (const w of [1100, 390]) { await p.size(w); await p.shot("cases-w" + w); }
    await common(p, "cases");
  },
  // 知识库、笔记本顶上的图版，和“我的偏好”页：先存几条记录，走几页，再截图；点一条柱、一个点，看筛选和卡片
  async pageplates(p) {
    await p.tab("notebook"); await p.sleep(800);
    await p.eval(`(async () => { for (const [k, t] of [["plan", "EWMA 图在自相关下的比较"], ["paper", "自相关过程的残差控制图"], ["paper", "变点检测综述"], ["log", "校准三张图"], ["log", "偏移扫描"], ["note", "第二节笔记"], ["task", "补一组 φ = 0.8 的模拟"]]) {
      const entry = { kind: k, title: t, topic: t, text: t };
      try { await post("/api/notebook/save", { entry }); } catch (e) { console.warn(k, e.message); } } })()`);
    await p.reload(); await p.sleep(1200); await p.tab("notebook"); await p.sleep(1500);
    await p.shot("notebook-filled"); await p.shot("notebook-filled-full", { full: true }); await p.theme("dark"); await p.shot("notebook-filled-dark"); await p.theme("light");
    for (const t of ["data", "analysis", "data", "cc", "data", "cc", "cmp", "data", "cc", "knowledge"]) { await p.tab(t); await p.sleep(300); }
    await p.tab("profile"); await p.sleep(1500); await p.shot("profile-filled"); await p.lang("en"); await p.sleep(500); await p.shot("profile-filled-en"); await p.lang("zh");
    await p.tab("knowledge"); await p.sleep(1200);
    await p.eval("(() => { const g = document.querySelector('#kbPlate g.ppbtn'); if (g) g.dispatchEvent(new MouseEvent('click', { bubbles: true })); })()"); await p.sleep(900); await p.shot("knowledge-filter");
    await p.eval("(() => { const g = document.querySelector('#kbPlate circle.ppbtn'); if (g) g.dispatchEvent(new MouseEvent('click', { bubbles: true })); })()"); await p.sleep(1200); await p.shot("knowledge-open-full", { full: true });
    await samples(p); await p.tab("sim"); await p.sleep(600); await p.click("#runPath"); await p.sleep(900); await p.done("runPath", 120000); await p.sleep(700); await p.shot("sim-path"); await p.shot("sim-path-full", { full: true });
    await p.eval("document.querySelector('#pathOut .setbtn').click()"); await p.sleep(500); await p.shot("sim-path-settings");
    await p.eval("(() => { const d = document.getElementById('svProcViz'); d.open = true; d.scrollIntoView(); })()"); await p.sleep(3000); await p.shot("sim-procviz");
    await p.lang("en"); await p.tab("diagram"); await p.sleep(1500); await p.shot("diagram-en-tpl"); await p.tab("guide"); await p.sleep(1500); await p.shot("guide-en"); await p.lang("zh");
  },
  // 还没算过时的样子：提示和“用内置数据试一下”；1000 宽时数据集列表的操作按钮
  async empties(p) {
    for (const t of ["cc", "analysis", "msa", "forecast", "cmp", "opt", "alarm"]) { await p.tab(t); await p.sleep(700); await p.shot("empty-" + t); }
    await p.eval("document.querySelector('#tab-cc .uxempty button').click()"); await p.tab("cc"); await p.sleep(3000); await p.shot("empty-cc-tried");
    await p.tab("home"); await p.sleep(500);
    await samples(p); await p.tab("data"); await p.sleep(600); await p.eval("document.getElementById('dsList').scrollIntoView()"); await p.sleep(400); await p.shot("dslist-wide");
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
  // 每种分析、每种图各算一次：看结果区的图版在各种内容下是否站得住；算不出来时把红字记进报告
  async "k-analysis"(p) { await kinds(p, "analysis", "anKind", "anRun", "anOut"); },
  async "k-msa"(p) { await kinds(p, "msa", "msaKind", "msaRun", "msaOut"); },
  async "k-cc"(p) { await kinds(p, "cc", "ccChart", "ccRun", "ccOut"); },
  // 其余要点按钮才有结果的地方
  async more(p) {
    await samples(p);
    const run = async (tab, btn, name, wait = 90000) => { await p.tab(tab); await p.sleep(500); if (!(await has(p, "#" + btn))) { p.note("没有按钮", btn); return; }
      await p.eval(`document.getElementById(${JSON.stringify(btn)}).click()`); await p.sleep(900); await p.done(btn, wait); await p.sleep(700); await p.errs(tab, name); await p.shot("m-" + name + "-full", { full: true }); };
    await run("sim", "runPath", "path"); await run("sim", "runVsi", "vsi");
    await run("explain", "xplCheckBtn", "xplcheck"); await run("explain", "xplDecBtn", "xpldec"); await run("explain", "xplModelBtn", "xplmodel");
    await run("nn", "nnTrainBtn", "nn"); await run("cc", "mlccRun", "mlcc");
    await run("method", "methodValidateBtn", "method");
    await p.tab("opt"); await p.set("optProblem", "economic"); await run("opt", "optRun", "opt-econ");
    await p.tab("cmp"); await p.set("cmpMode", "labeled"); await run("cmp", "cmpRun", "cmp-labeled");
    await p.tab("data"); await p.eval("(() => { const b = [...document.querySelectorAll('#tab-data button')].find(x => x.textContent.trim() === '一键体检'); if (b) b.click(); })()"); await p.sleep(5000); await p.errs("data", "health"); await p.shot("m-health-full", { full: true });
    await p.tab("paper"); await p.sleep(400); await p.eval("(() => { const h = document.querySelector('#tab-paper .pu-collapsed .pu-head'); if (h) h.click(); const b = [...document.querySelectorAll('#tab-paper button')].find(x => x.textContent.trim() === '新建论文'); if (b) b.click(); })()"); await p.sleep(1500); await p.errs("paper", "paper"); await p.shot("m-paper-full", { full: true });
    await p.tab("notebook"); await p.sleep(400); await p.eval("(() => { const b = [...document.querySelectorAll('#tab-notebook button')].find(x => x.textContent.trim() === '新建研究方案'); if (b) b.click(); })()"); await p.sleep(1200); await p.shot("m-notebook-full", { full: true });
  },
  // 需要另选数据列、规格限、故障标签才算得出来的那些：用内置数据按说明填好再算
  async fill(p) {
    await samples(p);
    const ds = (id, re) => p.eval(`(() => { const s = document.getElementById(${JSON.stringify(id)}); const o = s && [...s.options].find(o => ${re}.test(o.textContent)); if (!o) return "没有选项"; s.value = o.value; s.dispatchEvent(new Event("change", { bubbles: true })); return o.textContent; })()`);
    const pick = (id, re) => p.eval(`(() => { const s = document.getElementById(${JSON.stringify(id)}); if (!s) return "没有"; let n = 0; [...s.options].forEach(o => { const v = ${re}.test(o.value) || ${re}.test(o.textContent); if (s.multiple) o.selected = v; else if (v && !n) s.value = o.value; if (v) n++; }); s.dispatchEvent(new Event("input", { bubbles: true })); s.dispatchEvent(new Event("change", { bubbles: true })); return n; })()`);
    const go = async (tab, btn, name) => { await p.eval(`document.getElementById(${JSON.stringify(btn)}).click()`); await p.sleep(800); await p.done(btn, 120000); await p.sleep(700); await p.errs(tab, name); await p.shot("f-" + name + "-full", { full: true }); };
    await p.tab("cc"); await p.sleep(500);
    for (const k of ["c", "u", "laney_u", "p", "np", "laney_p"]) { await p.set("ccChart", k); await ds("ccDs", "/晶圆缺陷/"); await p.sleep(400); await p.set("ccChart", k); await pick("ccCol", "/defects/"); await p.set("ccNMode", "const"); await p.set("ccN", "100"); await p.sleep(400); await go("cc", "ccRun", "cc-" + k); }
    for (const k of ["t2", "gv"]) { await p.set("ccChart", k); await ds("ccDs", "/三变量/"); await p.sleep(400); await p.set("ccChart", k); await pick("ccCols", "/^(temperature|pressure|flow)$/"); await p.set("ccSubMode", "size"); await p.set("ccSize", "5"); await p.sleep(400); await go("cc", "ccRun", "cc-" + k); }
    await p.tab("analysis"); await p.sleep(400); await ds("anDs", "/轴径/");
    for (const k of ["capability", "nonnormal", "sixpack", "rational"]) { await p.set("anKind", k); await p.sleep(500); await pick("anCol", "/^diameter$/"); await p.set("anLsl", "9.95"); await p.set("anUsl", "10.05"); await p.set("anSubMode", "size"); await p.set("anSubSize", "5"); await p.sleep(300); await go("analysis", "anRun", "an-" + k); }
    await p.tab("msa"); await p.sleep(400); await ds("msaDs", "/量具 R/");
    await p.set("msaKind", "type1"); await p.sleep(400); await ds("msaDs", "/量具 R/"); await pick("msaOy", "/^measurement$/"); await p.set("msaOref", "10"); await p.set("msaOtol", "0.3"); await go("msa", "msaRun", "msa-type1");
    await p.set("msaKind", "linearity"); await p.sleep(400); await pick("msaLy", "/^measurement$/"); await pick("msaLref", "/^part$/"); await pick("msaLpart", "/^part$/"); await go("msa", "msaRun", "msa-linearity");
    await p.tab("cmp"); await p.set("cmpMode", "labeled"); await p.sleep(400); await ds("cmpDs", "/三变量/"); await p.sleep(400); await pick("cmpCols", "/^temperature$/"); await pick("cmpLabel", "/^fault$/"); await pick("cmpCause", "/^cause$/"); await p.set("cmpNormal", "0"); await p.set("cmpPhase1", "600"); await go("cmp", "cmpRun", "cmp-labeled");
    await p.tab("cc"); await p.eval("document.getElementById('mlccPanel') && (document.getElementById('mlccPanel').open = true)"); await ds("mlccDs", "/三变量/"); await p.sleep(400); await pick("mlccCols", "/^(temperature|pressure|flow)$/"); await go("cc", "mlccRun", "mlcc");
    await p.tab("explain"); await p.sleep(600);
    p.note("可选统计量", await p.eval("JSON.stringify([...document.querySelectorAll('#xplCheckPanel select, #xplFormula')].map(s => [s.id, s.options ? [...s.options].map(o => o.textContent).slice(0, 12) : s.value]))"));
    await p.eval("(() => { const s = document.querySelector('#xplCheckPanel select'); if (!s) return; const o = [...s.options].find(o => o.value && !o.disabled); if (o) { s.value = o.value; s.dispatchEvent(new Event('change', { bubbles: true })); } })()"); await p.sleep(400);
    for (const b of ["xplCheckBtn", "xplDecBtn", "xplModelBtn"]) await go("explain", b, b);
  },
  // AI 对话：连本机的假模型服务（mockai.mjs），控制台真的去算；再走一遍“请求删除 → 取消 → 再请求 → 确认”
  async aichat(p) {
    await samples(p); await p.tab("ai"); await p.sleep(600);
    await p.set("aiProvider", "lmstudio"); await p.sleep(300); await p.set("aiModel", "mock-model"); await p.set("aiBase", "http://127.0.0.1:1234/v1");
    await p.eval("document.getElementById('aiSave').click()"); await p.sleep(1200); await p.errs("ai", "保存设置"); await p.shot("ai-connected");
    const id = await p.eval("(DATASETS.find(d => /轴径/.test(d.name)) || {}).id"), n0 = await p.eval("DATASETS.length");
    const ask = async (q) => { await p.set("aiInput", q); await p.eval("document.getElementById('aiSend').click()"); await p.sleep(500); await p.done("aiSend", 60000); await p.sleep(500); };
    await ask(`用数据集 ${id} 画 X̄-R 控制图，告诉我过程稳不稳定`); await p.shot("ai-chat"); await p.shot("ai-chat-full", { full: true });
    await p.eval("document.querySelectorAll('#aiLog details.step')[1] && (document.querySelectorAll('#aiLog details.step')[1].open = true)"); await p.shot("ai-chat-step-full", { full: true });
    await ask(`把数据集 ${id} 删掉`); await p.eval("(document.querySelector('.aidelbox') || document.body).scrollIntoView({ block: 'center' })"); await p.sleep(300);
    p.note("确认框", (await p.eval("(document.querySelector('.aidelbox') || {}).innerText || '没有弹出'")).replace(/\n/g, " / ")); await p.shot("ai-delete-full", { full: true });
    await p.theme("dark"); await p.shot("ai-delete-dark-full", { full: true }); await p.theme("light");
    await p.eval("document.querySelector('.aidelno').click()"); await p.sleep(700); p.note("点取消后数据集数", `${n0} → ${await p.eval("DATASETS.length")}`); await p.shot("ai-delete-cancelled-full", { full: true });
    await ask(`把数据集 ${id} 删掉`); await p.eval("[...document.querySelectorAll('.aidelok')].pop().click()"); await p.sleep(1200); p.note("点确认删除后数据集数", `${n0} → ${await p.eval("DATASETS.length")}，这一份还在：${await p.eval(`DATASETS.some(d => d.id === ${JSON.stringify(id)})`)}`); await p.shot("ai-delete-done-full", { full: true });
    await p.lang("en"); await p.sleep(400); await p.shot("ai-chat-en-full", { full: true }); await p.lang("zh");
    await p.size(390); await p.shot("ai-chat-w390-full", { full: true }); await p.size(1440);
    await p.tab("cc"); await p.click("#ccRun", { force: true }); await p.done("ccRun"); await p.click("#dockFab"); await p.sleep(400);
    await p.set("dockInput", "解释一下这个结果"); await p.eval("document.getElementById('dockSend').click()"); await p.sleep(500); await p.done("dockSend", 60000); await p.sleep(500); await p.shot("ov-dock-chat");
    await p.click("#dockClose"); await p.tab("ai"); await p.reload(); await p.tab("ai"); await p.sleep(900); await p.shot("ai-chat-reload-full", { full: true });
    await p.eval("post('/api/ai/reset', {})");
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
    await p.tab("cmp"); await p.set("cmpMode", "simulation"); await p.sleep(500); await p.shot("cmp-empty");
    await p.set("cmpDeltas", "0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3");
    await p.click("#cmpRun", { force: true }); await p.done("cmpRun", 180000);
    await p.shot("cmp"); await p.shot("cmp-full", { full: true });
    if (await has(p, "#cmpOut input[type=range]")) { await p.drag("#cmpOut input[type=range]", 0.75); await p.sleep(1500); await p.shot("cmp-slider"); }
    await p.theme("dark"); await p.shot("cmp-dark"); await p.theme("light");
    await p.lang("en"); await p.shot("cmp-en"); await p.lang("zh");
    for (const w of [1920, 1100, 390]) { await p.size(w, w === 1920 ? 1080 : 900); await p.shot("cmp-w" + w); }
    await common(p, "cmp");
  },
};
