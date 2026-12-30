"use strict";
// AI 操作页面：这一组页面怎么填、怎么点（服务器一侧的参数清单在 spc_lab/studio/page_specs/g_data.py）。
// 用 pagedrive.js 里的 adGo / adSet / adCheck / adClickWait 等；每个工具写成 AI_DRIVERS[工具名] = async (act) => {...}，
// 填不上时 throw adErr(原因, true)（改在后台算），页面报错时 throw adErr(页面上的报错)。
//
// “数据”页：整理当前数据集、数据预览（筛选、排序、各列概况）、数据体检、常用文献数据结构、结构与故障视图；
// “案例应用 → 真实数据集”页：载入真实数据、案例分析。每次都先回到页面默认（重新打开预览、重新选结构、重新载入案例），
// 再填这次说了的设置。

// 等到 cond() 为真，最多 ms 毫秒
async function adpUntil(cond, ms, what) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { if (cond()) return true; } catch (e) { /* 还没准备好 */ } await adWait(100); }
  if (what) throw adErr(what);
  return false;
}
function adpDsName(id) { const d = (typeof DATASETS !== "undefined" ? DATASETS : []).find(x => x.id === id); return d ? d.name : id; }
// 和用户在“数据集”列表里点“预览”一样：打开这份数据集的预览（列概况卡片、可筛选的数据表、整理面板、结构与故障视图）
async function adpPreview(id) {
  adGo("data");
  adOpen("dpList");
  if (typeof preview !== "function") throw adErr(adT("数据页没有预览功能", "The data page has no preview"), true);
  await preview(id);
  const out = $("dsPreview");
  const bad = out && out.querySelector(":scope > .msg.err");
  if (bad && !out.querySelector("h2")) throw adErr(bad.textContent.trim());
  if (out && out.scrollIntoView) out.scrollIntoView({ block: "start" });
  return out;
}
const adpLoadingText = () => adT("正在读取……", "Loading…");
async function adpExploreIdle(root) {
  await adpUntil(() => { const m = root.querySelector(".dpx-status"); return m && !m.textContent.includes(adpLoadingText()); }, 60000,
    adT("数据预览等了太久还没读出来", "The data preview took too long"));
  const m = root.querySelector(".dpx-status");
  if (m && m.classList.contains("err")) throw adErr(m.textContent.trim());
}
function adpSetEl(n, v) {
  n.value = v === null || v === undefined ? "" : String(v);
  n.dispatchEvent(new Event("input", { bubbles: true }));
  n.dispatchEvent(new Event("change", { bubbles: true }));
  adMark(n);
}
// “真实数据集”页：等清单读出来；找某份数据的卡片
async function adpCasesReady() {
  adGo("cases");
  // 清单按现在的数据集重新读一遍（刚载入的数据在卡片上才有编号）
  await adpUntil(() => $("casesList"), 10000, adT("“真实数据集”页没有打开", "The real-dataset page did not open"));
  if (typeof csLoad === "function") await csLoad();
  await adpUntil(() => typeof CS !== "undefined" && CS.list && document.querySelector("#casesList .cs-group"), 20000,
    adT("“真实数据集”页的清单读不出来", "The real-dataset list did not load"));
}
function adpCaseItems() {
  const L = (typeof CS !== "undefined" && CS.list) || {};
  return [...(L.mine || []), ...(L.library || []), ...(L.builtin || []), ...(L.public || [])];
}
function adpCaseCard(item) {
  const key = String(item.key || item.id || "");
  return [...document.querySelectorAll("#casesList .cs-card")].find(c => c.dataset.kind === item.kind && c.dataset.key === key) || null;
}
// 卡片上的小图（滚到眼前时按自动设置算一张控制图，也是 /api/case/run）不算这一步的结果：已载入的先在后台取好，
// 免得它们混进这一次页面计算的结果里
async function adpQuietThumbs() {
  if (typeof CS_THUMBS === "undefined" || typeof homePost !== "function") return;
  const tag = AI_DRIVE.tag;
  try {
    AI_DRIVE.tag = null;
    // 没有数值列的数据（例如属性一致性的评级表）画不了小图：不替页面去取（页面自己取时也只是不显示小图）
    const hasNum = (id) => { const d = (typeof DATASETS !== "undefined" ? DATASETS : []).find(x => x.id === id);
      return !d || !Array.isArray(d.numeric) || d.numeric.length > 0; };
    adpCaseItems().filter(it => it.loaded && it.id && !CS_THUMBS.has(it.id) && hasNum(it.id))
      .forEach(it => CS_THUMBS.set(it.id, homePost("/api/case/run", { dataset: it.id })));
  } finally { AI_DRIVE.tag = tag; }
  await Promise.allSettled([...CS_THUMBS.values()]);
}
// 点卡片上的“用这个数据做案例分析”：载入，并按自动设置做一次案例分析（页面默认）
async function adpOpenCard(card) {
  const go = card.querySelector(".cs-go");
  if (!go) throw adErr(adT("卡片上没有“用这个数据做案例分析”按钮", "The card has no case-study button"), true);
  const before = CS.last;
  adMark(go);
  const ret = go.onclick ? go.onclick(new MouseEvent("click")) : go.click();
  if (ret && typeof ret.then === "function") await ret;
  const m = card.querySelector(".msg");
  if (m && m.classList.contains("err")) throw adErr(m.textContent.trim());
  const sum = $("caseSummary"), e2 = sum && sum.querySelector(".msg.err");
  if (e2) throw adErr(e2.textContent.trim());
  if (CS.last === before) throw adErr(adT("页面没有做出案例分析", "The page produced no case study"));
}

Object.assign(AI_DRIVERS, {
  // 数据页：整理当前数据集（预览下面的“整理当前数据集”）
  async transform_dataset(act) {
    const p = act.params, cols = Array.isArray(p.columns) ? p.columns : [];
    adDataset(p.dataset, [...cols, p.group]);
    await adpPreview(p.dataset);
    const sel = $("tfCols");
    if (!sel || $("tfPanel").classList.contains("hidden")) throw adErr(adT("找不到“整理当前数据集”", "The tidy panel is missing"), true);
    [...sel.options].forEach(o => { o.selected = cols.includes(o.value); });
    sel.dispatchEvent(new Event("change", { bubbles: true })); adMark(sel);
    const picked = [...sel.selectedOptions].map(o => o.value);
    if (["select", "stack"].includes(p.op) && JSON.stringify(picked) !== JSON.stringify(cols))
      throw adErr(adT("页面上的多选框按数据集里的列顺序选列，不能按要求的顺序排列所选列", "The page picks columns in the dataset's order, not the requested order"), true);
    if (picked.length !== new Set(cols).size) throw adErr(adT("所选列没有全选上", "Not all columns could be picked"), true);
    // 这次没用到的设置回到页面默认
    if (p.op === "subgroup") adSet("tfSize", p.size); else adReset("tfSize", "5");
    if (p.op === "diff") {
      adSet("tfGroup", p.group || "");
      const k = $("tfKeep"); if (k) { k.checked = !!p.keep; k.dispatchEvent(new Event("change", { bubbles: true })); adMark(k); }
    } else { adReset("tfGroup", ""); const k = $("tfKeep"); if (k) k.checked = false; }
    const btn = { select: "tfSelect", dropna: "tfDrop", stack: "tfStack", subgroup: "tfSub", diff: "tfDiff" }[p.op];
    if (!btn || !$(btn)) throw adErr(adT(`页面上没有“${p.op}”这种整理`, `The page has no “${p.op}” operation`), true);
    const before = new Set(DATASETS.map(d => d.id));
    await adClickWait(btn, { msg: "tfMsg", done: () => DATASETS.some(d => !before.has(d.id)) || $("tfMsg").classList.contains("err"), timeout: 120000 });
    if ($("tfMsg").classList.contains("err")) throw adErr($("tfMsg").textContent.trim());
  },

  // 数据页：数据预览里的筛选条和可排序的表
  async filter_dataset_rows(act) {
    const p = act.params, fl = p.filters || [];
    adDataset(p.dataset, [...fl.map(f => f.column), p.sort && p.sort.column]);
    await adpPreview(p.dataset);
    await adpUntil(() => typeof DPX !== "undefined" && DPX.state().id === p.dataset && DPX.state().root, 30000,
      adT("数据预览没有打开", "The data preview did not open"));
    const root = DPX.state().root;
    await adpExploreIdle(root);
    for (const f of fl) {
      const col = root.querySelector(".dpx-fcol"), op = root.querySelector(".dpx-fop"), val = root.querySelector(".dpx-fval");
      const add = root.querySelector(".dpx-fbar button");
      if (!col || !op || !val || !add) throw adErr(adT("找不到数据预览的筛选条", "The filter bar is missing"), true);
      if (![...col.options].some(o => o.value === f.column)) throw adErr(adT(`筛选条里没有“${f.column}”这一列`, `The filter bar has no column “${f.column}”`), true);
      adpSetEl(col, f.column);
      if (![...op.options].some(o => o.value === f.op))
        throw adErr(adT(`“${f.column}”这一列的筛选条里没有“${f.op}”这个条件（文字列只有 等于、不等于、包含、缺失、非缺失）`,
          `The filter bar has no condition “${f.op}” for column “${f.column}” (text columns: equals, not equal, contains, missing, not missing)`), true);
      adpSetEl(op, f.op);
      val.value = ["missing", "present"].includes(f.op) ? "" : String(f.value ?? ""); adMark(val);
      const n0 = DPX.state().filters.length;
      add.click();
      if (DPX.state().filters.length !== n0 + 1) throw adErr(adT(`筛选条件 ${f.column} ${f.op} 没加上`, `Could not add the condition ${f.column} ${f.op}`), true);
      await adpExploreIdle(root);
      if (DPX.state().filters.length !== n0 + 1) throw adErr(adT(`筛选条件 ${f.column} ${f.op} 页面上没有用上`, `The page dropped the condition ${f.column} ${f.op}`));
    }
    if (p.sort && p.sort.column) {
      const clicks = p.sort.desc ? 2 : 1;
      for (let i = 0; i < clicks; i++) {
        const th = [...root.querySelectorAll("th.dpx-sortable")].find(t => (t.querySelector("span") || {}).textContent === p.sort.column);
        if (!th) throw adErr(adT(`表头里没有“${p.sort.column}”这一列`, `The table has no column “${p.sort.column}”`), true);
        adMark(th); th.onclick();
        await adpExploreIdle(root);
      }
      const s = DPX.state().sort;
      if (!s || s.column !== p.sort.column || !!s.desc !== !!p.sort.desc) throw adErr(adT("排序没有设上", "Could not set the sort order"), true);
    }
    if (root.scrollIntoView) root.scrollIntoView({ block: "start" });
  },

  // 数据页：打开预览（各列概况卡片）
  async profile_dataset(act) {
    const p = act.params;
    adDataset(p.dataset);
    await adpPreview(p.dataset);
    await adpUntil(() => typeof DPX !== "undefined" && DPX.state().id === p.dataset && DPX.state().profile, 30000,
      adT("页面上没有显示各列概况", "The column overview did not appear"));
    const strip = document.querySelector("#dsPreview .dpx-stripbox"); if (strip) adMark(strip);
  },

  // 数据页：预览里的“结构与故障视图”（只给模拟数据画）
  async dataset_fault_view(act) {
    const p = act.params;
    const ds = adDataset(p.dataset);
    const m = (ds && ds.meta) || {};
    if (ds && !(ds.source === "simulated" && (m.tau || m.generator || m.request)))
      throw adErr(adT(`数据页的预览只给模拟数据画结构与故障视图：“${ds.name}”不是控制台生成的模拟数据`,
        `The data page draws the structure and fault view only for simulated data: “${ds.name}” was not generated by the console`));
    await adpPreview(p.dataset);
    await adpUntil(() => document.querySelector("#dsPreview .sv-dsview details"), 30000,
      adT("页面上没有画出结构与故障视图", "The structure and fault view did not appear"));
    const v = document.querySelector("#dsPreview .sv-dsview"); adMark(v); if (v.scrollIntoView) v.scrollIntoView({ block: "start" });
  },

  // 数据页：数据体检（页面最下面的“数据体检与实证建议”）
  async data_health_check(act) {
    const p = act.params, cols = Array.isArray(p.columns) ? p.columns : [];
    adDataset(p.dataset, [...cols, p.time_col, p.label_col]);
    adGo("data");
    if (typeof healthInit !== "function") throw adErr(adT("数据页没有数据体检", "The data page has no health check"), true);
    if (!healthInstances.length) healthInit();
    const box = $("healthBox");
    const ui = healthInstances.find(u => box && box.contains(u.run)) || healthInstances[0];
    if (!ui) throw adErr(adT("找不到数据体检面板", "The health-check panel is missing"), true);
    if (ui.panelUi && typeof ui.panelUi.set === "function") { try { ui.panelUi.set(true, false); } catch (e) { /* 只是展开 */ } }
    // 回到页面默认：清掉上次勾的列，时间列、标签列回到“按列名自动识别”，再选数据集（页面按列角色默认勾测量列）
    [...ui.cols.options].forEach(o => { o.selected = false; });
    ui.time.value = "__auto"; ui.label.value = "__auto";
    adpSetEl(ui.ds, p.dataset);
    if (ui.ds.value !== p.dataset) throw adErr(adT("数据体检的数据集选不上", "Could not pick the dataset"), true);
    if (cols.length) {
      const have = [...ui.cols.options].map(o => o.value);
      const miss = cols.filter(c => !have.includes(c));
      if (miss.length) throw adErr(adT(`数据体检的“数值列”里没有：${miss.join("、")}`, `Not among the numeric columns: ${miss.join(", ")}`), true);
      [...ui.cols.options].forEach(o => { o.selected = cols.includes(o.value); });
      ui.cols.dispatchEvent(new Event("change", { bubbles: true })); adMark(ui.cols);
    }
    for (const [k, s] of [["time_col", ui.time], ["label_col", ui.label]]) {
      if (p[k] === undefined || p[k] === null) continue;
      if (![...s.options].some(o => o.value === p[k])) throw adErr(adT(`“${p[k]}”不在可选的列里`, `“${p[k]}” is not an option`), true);
      adpSetEl(s, p[k]);
    }
    const before = ui.res;
    adMark(ui.run);
    await ui.run.onclick();
    if (ui.msg.classList.contains("err")) throw adErr(ui.msg.textContent.trim());
    if (ui.res === before || !ui.res) throw adErr(adT("页面没有做出体检结果", "The page produced no health-check result"));
    if (box && box.scrollIntoView) box.scrollIntoView({ block: "start" });
  },

  // 数据页：常用文献数据结构（预设）
  async structure_simulate(act) {
    const p = act.params, f = p.fault || { type: "none" };
    adGo("data");
    adOpen("dpStruct");
    await adpUntil(() => document.querySelector("#structBox .sv-card"), 20000, adT("预设结构目录读不出来", "The structure catalogue did not load"));
    const card = document.querySelector(`#structBox .sv-card[data-skey="${CSS.escape(String(p.structure))}"]`);
    if (!card) throw adErr(adT(`页面上没有“${p.structure}”这种结构`, `The page has no structure “${p.structure}”`), true);
    card.click(); adMark(card);          // 重新选一次结构：参数和故障回到这种结构的默认值
    const sbox = $("structBox"); if (sbox && sbox.scrollIntoView) sbox.scrollIntoView({ block: "start" });   // 让用户看到填的是哪一块
    await adpUntil(() => $("svGen") && $("sv_ftype"), 10000, adT("结构的设置没有显示出来", "The structure settings did not appear"));
    // 结构编辑器里改过的（已编辑）也恢复为预设结构
    const tag = document.querySelector("#svEdit .sv-tag");
    if (tag && !tag.hasAttribute("hidden")) {
      const rb = [...document.querySelectorAll("#svEdit button")].find(b => /恢复为预设结构|Restore the preset/.test(b.textContent));
      if (rb) rb.click(); else throw adErr(adT("结构编辑过，恢复不了预设结构", "Could not restore the preset structure"), true);
    }
    for (const [k, v] of Object.entries(p.params || {})) adSet("sv_p_" + k, v);
    adSet("sv_n", p.n); adSet("sv_seed", p.seed); adSet("sv_name", p.name || "");
    adSet("sv_ftype", f.type || "none");      // 换故障类型时页面按当时的行数重画故障参数（τ 取行数的一半）
    for (const [k, v] of Object.entries(f)) {
      if (k === "type" || v === undefined || v === null) continue;
      if (k === "vars") { adSet("sv_f_vars", (Array.isArray(v) ? v : [v]).map(x => Number(x) + 1).join(", ")); continue; }
      if (k === "root") {
        await adpUntil(() => $("sv_f_root") && [...$("sv_f_root").options].some(o => o.value === String(v)), 10000);
        adSet("sv_f_root", v); continue;
      }
      adSet("sv_f_" + k, v);
    }
    if ($("sv_f_root") && !$("sv_f_root").value)      // 因果结构的根因变量要等预览读出变量名
      await adpUntil(() => $("sv_f_root").value, 10000, adT("故障根因变量没有列出来", "The root-cause list did not load"));
    // 读回来核对（页面按这些输入框生成）
    const bad = [];
    const same = (id, v) => { const n = $(id); if (!n) return false; return typeof v === "number" ? adNum(n.value, v) : String(n.value) === String(v); };
    for (const [k, v] of Object.entries(p.params || {})) if (!same("sv_p_" + k, v)) bad.push(k);
    if (!same("sv_n", p.n)) bad.push("n");
    if (!same("sv_seed", p.seed)) bad.push("seed");
    if ($("sv_ftype").value !== (f.type || "none")) bad.push("fault.type");
    for (const [k, v] of Object.entries(f)) {
      if (k === "type" || v === null || v === undefined) continue;
      if (k === "vars") {
        const got = $("sv_f_vars") ? $("sv_f_vars").value.split(/[,，\s]+/).filter(Boolean).map(x => Number(x) - 1) : null;
        if (JSON.stringify(got) !== JSON.stringify((Array.isArray(v) ? v : [v]).map(Number))) bad.push("vars");
        continue;
      }
      if (!same("sv_f_" + k, v)) bad.push("fault." + k);
    }
    if (bad.length) throw adErr(adT("页面上没填对：", "Could not fill: ") + bad.join(", "), true);
    const btn = $("svGen"), msg = btn.parentNode && btn.parentNode.nextElementSibling;
    const before = new Set(DATASETS.map(d => d.id));
    adMark(btn);
    await btn.onclick();
    if (msg && msg.classList.contains("err")) throw adErr(msg.textContent.trim());
    if (!DATASETS.some(d => !before.has(d.id))) throw adErr(adT("页面没有生成新的数据集", "No new dataset was generated"));
  },

  // 真实数据集页：载入一份真实数据（点卡片上的“用这个数据做案例分析”，页面接着按自动设置做案例分析）
  async open_real_dataset(act) {
    const p = act.params;
    await adpCasesReady();
    const item = adpCaseItems().find(x => x.kind === p.kind && (
      p.kind === "builtin" ? x.key === p.key
        : p.kind === "public" ? (x.key === p.key || x.key === p.name || x.name === p.name || x.name === p.key)
          : x.id === p.id));
    if (!item) throw adErr(adT("“真实数据集”页上没有这份数据的卡片（隐藏了的内置数据、没下载的公开数据不列）",
      "The real-dataset page has no card for these data (hidden built-in data and public data not downloaded are not listed)"), true);
    const card = adpCaseCard(item);
    if (!card) throw adErr(adT("找不到这份数据的卡片", "The card for these data is missing"), true);
    await adpQuietThumbs();
    await adpOpenCard(card);
  },

  // 真实数据集页：案例分析（先点卡片按自动设置分析，说了设置时再在“改设置重新分析”里填好重算）
  async run_case_analysis(act) {
    const p = act.params;
    adDataset(p.dataset, [p.column, p.by]);
    await adpCasesReady();
    const item = adpCaseItems().find(x => x.id === p.dataset);
    if (!item) throw adErr(adT(`“真实数据集”页只对列在那一页上的真实数据做案例分析，“${adpDsName(p.dataset)}”不在那一页的列表里`,
      `The real-dataset page only analyses the real data listed there; “${adpDsName(p.dataset)}” is not listed`), true);
    const card = adpCaseCard(item);
    if (!card) throw adErr(adT("找不到这份数据的卡片", "The card for these data is missing"), true);
    await adpQuietThumbs();
    await adpOpenCard(card);
    const want = ["column", "chart", "phase1", "by"].some(k => p[k] !== undefined && p[k] !== null);
    if (!want) return;
    const adv = document.querySelector("#caseSummary .cs-adv"); if (adv) adv.open = true;
    if (!$("csRerun")) throw adErr(adT("找不到“改设置重新分析”", "The re-run settings are missing"), true);
    if (p.chart) adSet("csChart", p.chart);
    if (p.column) adSet("csCol", p.column);
    if (p.by !== undefined && p.by !== null) adSet("csBy", p.by);
    if (p.phase1 !== undefined && p.phase1 !== null) adSet("csPhase1", p.phase1);
    const ch = $("csChart").value;
    if (p.by && !["xbar_r", "xbar_s"].includes(ch)) throw adErr(adT("页面上只有 X̄-R、X̄-S 图才用子组列", "Only X̄-R / X̄-S charts use the subgroup column on this page"), true);
    const bad = [];
    if (p.chart && ch !== p.chart) bad.push("chart");
    if (p.column && $("csCol").value !== p.column) bad.push("column");
    if (p.phase1 && !adNum($("csPhase1").value, p.phase1)) bad.push("phase1");
    if (bad.length) throw adErr(adT("页面上没填对：", "Could not fill: ") + bad.join(", "), true);
    const before = CS.last;
    adMark("csRerun");
    $("csRerun").onclick();
    await adpUntil(() => CS.last !== before || ($("csRunMsg") && $("csRunMsg").classList.contains("err")), 120000,
      adT("页面上等了太久还没算完", "The page took too long"));
    if (CS.last === before) throw adErr(($("csRunMsg") && $("csRunMsg").textContent.trim()) || adT("页面报错", "The page reported an error"));
    const out = $("caseOut"); if (out && out.scrollIntoView) out.scrollIntoView({ block: "start" });
  },
});
