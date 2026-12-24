"use strict";
// 论文复现：① 读入文件 ② AI 读论文（或只用规则提取）③ 核对提取结果 ④ 复现方案 ⑤ 运行与对比。
// 文件从“方法设计”页最上方的统一上传入口进来（选“复现这篇论文”）：method.js 读出文字后调用 reproStartWith(读入结果)，
// 它在方法设计页里建好 <div id="reproBox"> 并从第 ② 步开始。也可以直接调用 reproInit()（找到 #reproBox 时也会自己启动）。
// 依赖 common.js（$、el、post、busy、fail、table、figure、svgEl、color、fmt）。
// 英文界面文字在 REPRO_I18N（主程序合并进 i18n.js 的对照表；这里在 I18N_DICT 存在时也会自动合并）。

let REPRO_INITED = false;
const REPRO = { pages: null, filename: "", extraction: null, source: "", plan: null, options: {}, result: null,
  compare: null, preview: null, previewKey: "", card: null };

const REPRO_FAMILIES = [["ewma", "EWMA"], ["cusum", "CUSUM"], ["shewhart", "Shewhart"], ["mewma", "MEWMA"],
  ["mcusum", "MCUSUM"], ["hotelling_t2", "Hotelling T²"], ["mc1", "MC1"], ["pca", "PCA"], ["glr_mean", "GLR"],
  ["adaptive_ewma", "AEWMA"], ["custom", "自定义统计量"]];

function reproStyle() {
  if ($("repro-style")) return;
  const s = el("style", { id: "repro-style" });
  s.textContent = `
.repro-steps{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 12px}
.repro-steps span{font-size:12px;border-radius:0;padding:3px 10px;background:var(--surface-hover);border:1px solid var(--accent-border);color:var(--text-2)}
.repro-steps span.on{background:var(--green);color:var(--text-on-accent);border-color:transparent}
.repro-row{display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end;margin:6px 0}
.repro-row>label{flex:1;min-width:130px;display:flex;flex-direction:column;gap:3px;font-size:12px;color:var(--muted)}
.repro-row>label.repro-wide{flex:3;min-width:260px}
.repro-row input,.repro-row select,.repro-row textarea{width:100%}
.repro-text{width:100%;min-height:120px;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12.5px;line-height:1.45;white-space:pre-wrap}
.repro-actions{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:8px}
.repro-sec{border-top:1px dashed var(--border);margin-top:12px;padding-top:8px}
.repro-sec h3{font-size:14px;margin:4px 0 6px;display:flex;gap:8px;align-items:baseline}
.repro-ref{font-size:11px;color:var(--text-muted);font-weight:normal}
.repro-grid{border-collapse:collapse;margin:6px 0;font-size:12px}
.repro-grid td,.repro-grid th{border:1px solid var(--border);padding:2px}
.repro-grid input{width:78px;border:none;background:transparent;padding:3px;font-size:12px;text-align:right}
.repro-grid th input{text-align:center;font-weight:600;width:110px}
.repro-grid td.repro-d input{text-align:center;font-weight:600;background:var(--surface-sunken)}
.repro-cmp td.repro-bad{background:var(--danger-bg);color:var(--danger-text);font-weight:600}
.repro-cmp td.repro-ok{background:var(--success-bg)}
.repro-cmp td.repro-na{color:var(--text-muted)}
.repro-tag{display:inline-block;font-size:11px;border-radius:0;padding:1px 7px;margin:1px 3px 1px 0;background:var(--surface-hover);border:1px solid var(--accent-border)}
.repro-tag.warn{background:var(--warning-bg);border-color:var(--warning-border)}
.repro-assume li{margin:3px 0}
.repro-assume .repro-where{font-size:11px;color:var(--text-muted);margin-left:6px}
.repro-box{background:var(--surface-sunken);border:1px solid var(--border);border-radius:0;padding:8px;margin:6px 0;font-size:12.5px;white-space:pre-wrap;word-break:break-word;max-height:260px;overflow:auto}
.repro-interp{border-left:3px solid var(--green);padding:6px 10px;margin:8px 0;background:var(--surface-subtle)}
.repro-interp.warn,.repro-interp.bad{border-left-color:var(--orange);background:var(--warning-bg)}
.repro-interp h4{margin:6px 0 2px;font-size:13px}
.repro-interp ul{margin:2px 0;padding-left:18px}
.repro-hidden{display:none}
.repro-chk{display:flex;gap:6px;align-items:center;margin:6px 0;font-size:13px}
.repro-chk input{width:auto}
`;
  document.head.append(s);
}

// ---------------------------------------------------------------- 小工具
function reproField(label, input, cls) {
  const l = el("label", cls ? { class: cls } : {});
  l.append(el("span", {}, label), input);
  return l;
}
function reproSelect(options, value) {
  const s = el("select");
  options.forEach(([v, t]) => { const o = el("option", { value: v }, t); if (String(v) === String(value)) o.selected = true; s.append(o); });
  return s;
}
function reproNum(v) { if (v === "" || v === null || v === undefined) return null; const x = Number(String(v).replace("−", "-")); return Number.isFinite(x) ? x : null; }
function reproBind(input, obj, key, kind) {
  // 输入框直接改写抽取结果（kind: text | num | int | bool | list）
  const cur = obj[key];
  if (input.type === "checkbox") input.checked = !!cur;
  else if (kind === "list") input.value = (cur || []).join(", ");
  else input.value = cur === null || cur === undefined ? "" : String(cur);
  const upd = () => {
    let v = input.type === "checkbox" ? input.checked : input.value;
    if (kind === "num" || kind === "int") {
      // 填的不是数字（含数字框里浏览器判成 badInput 的）时标红并说明；空着表示论文里没有这个值，不标红
      const bad = !!(input.validity && input.validity.badInput) || (String(v).trim() !== "" && reproNum(v) === null);
      reproMark(input, !bad);
      v = reproNum(v);
      if (kind === "int" && v !== null) v = Math.round(v);
    }
    else if (kind === "bool") v = v === "" ? null : v === "true";
    else if (kind === "list") v = String(v).split(/[,，\s]+/).map(reproNum).filter(x => x !== null);
    else if (kind === "nullable") v = v === "" ? null : v;
    obj[key] = v;
    reproDirty();
  };
  input.addEventListener(input.tagName === "SELECT" || input.type === "checkbox" ? "change" : "input", upd);
  // 数字框里敲字母时浏览器值一直是空串，可能不发 input、只在离开时发 change：也在 change 时检查并标红
  if ((kind === "num" || kind === "int") && input.tagName !== "SELECT" && input.type !== "checkbox") input.addEventListener("change", upd);
  return input;
}
// 交给公共的 saveFile：返回保存结果，页面上的提示按结果写（取消了就说取消了）
function reproDownload(text, filename, mime) {
  const blob = new Blob([text], { type: mime || "text/plain;charset=utf-8" });
  if (typeof saveFile === "function") return saveFile(blob, filename, { notice: false });
  const a = el("a", { href: URL.createObjectURL(blob), download: filename }); document.body.append(a); a.click(); a.remove();
  return Promise.resolve({ ok: true, mode: "browser", name: filename });
}
function reproMsg(id, text, cls) { const m = $(id); if (!m) return; m.className = "msg" + (cls ? " " + cls : ""); m.textContent = text || ""; }
function reproStep(n) {
  document.querySelectorAll("#reproSteps span").forEach((s, i) => s.classList.toggle("on", i < n));
}
function reproDirty() {
  // 抽取结果改了：方案和结果需要重新生成；已有的结果、对比和“导出 CSV/JSON”标旧、不可点
  if (REPRO.plan) { const b = $("reproPlanStale"); if (b) b.classList.remove("repro-hidden"); }
  if (typeof ResultState !== "undefined") ResultState.stale("repro");
}
// 表格里的数字格：填的不是数字时框标红并说明（以前读不出数字就悄悄保留旧值、不提示）
function reproMark(inp, ok) {
  inp.classList.toggle("rs-badfield", !ok);
  if (ok) { inp.removeAttribute("aria-invalid"); if (inp.dataset.reproTitle !== undefined) { inp.title = inp.dataset.reproTitle; delete inp.dataset.reproTitle; } }
  else { inp.setAttribute("aria-invalid", "true"); if (inp.dataset.reproTitle === undefined) inp.dataset.reproTitle = inp.title || ""; inp.title = tr("这里须填数字（空着表示论文里没有这个值）"); }
}
function reproRefTag(ref) { return ref ? el("span", { class: "repro-ref" }, "出处：" + ref) : el("span", { class: "repro-ref" }); }

// ---------------------------------------------------------------- ① 取文字（由方法设计页的统一上传入口读入）
// r：/api/method/read_file 或 /api/repro/extract_text 的结果 {pages, n_pages, chars, engine, warnings, preview, sections, filename}
function reproStartWith(r) {
  if (!REPRO_INITED) reproInit();
  if (!REPRO_INITED || !r || !r.pages) return;
  Object.assign(REPRO, { extraction: null, source: "", plan: null, options: {}, result: null, compare: null, card: null });
  REPRO.filename = r.filename || "";
  ["reproP3", "reproP4", "reproP5"].forEach(id => { const n = $(id); if (n) n.classList.add("repro-hidden"); });
  ["reproForm", "reproPlanOut", "reproResults", "reproPreviewOut"].forEach(id => { const n = $(id); if (n) n.innerHTML = ""; });
  ["reproExtractMsg", "reproPlanMsg", "reproRunMsg"].forEach(id => reproMsg(id, ""));
  const fn = $("reproFileName"); if (fn) fn.textContent = REPRO.filename ? "文件：" + REPRO.filename : "粘贴的文字";
  reproGotText(r);
}
function reproGotText(r) {
  REPRO.pages = r.pages; REPRO.preview = null; REPRO.previewKey = "";
  const how = { paste: "粘贴", pypdf: "pypdf", stdlib: "标准库解析", docx: "Word", tex: "LaTeX", md: "Markdown", txt: "纯文本" }[r.engine] || r.engine;
  reproMsg("reproTextMsg", `读到 ${r.n_pages} 页、${r.chars.toLocaleString()} 个字符（${how}）。` +
    (r.warnings && r.warnings.length ? "注意：" + r.warnings.join("；") : ""), r.warnings && r.warnings.length ? "warn" : "ok");
  const out = $("reproTextOut"); out.innerHTML = "";
  out.append(el("p", { class: "small" }, "按标题切分出的章节（第 ② 步只发送摘要、方法、模拟和像表格的部分）："));
  out.append(table(["章节", "类型", "页", "字数"], r.sections.slice(0, 40).map(s => [s.title, reproKindName(s.kind), s.page, s.chars]), { left: 2 }));
  const det = el("details"); det.append(el("summary", {}, "看看读出的文字（前 1500 字）"), el("div", { class: "repro-box" }, r.preview));
  out.append(det);
  reproStep(1);
  $("reproP2").classList.remove("repro-hidden");
}
function reproKindName(k) {
  return { front: "开头", abstract: "摘要", intro: "引言", method: "方法", simulation: "模拟", empirical: "实证", conclusion: "结论",
    references: "参考文献", appendix: "附录", table: "表格区域", keywords: "关键词", ack: "致谢", other: "其他" }[k] || k;
}

// ---------------------------------------------------------------- ② 读论文
async function reproLoadPrompt() {
  try { const r = await post("/api/repro/prompts_get", {}); $("reproPrompt").value = r.current; $("reproGuard").textContent = r.guard;
    reproMsg("reproPromptMsg", r.custom ? "正在使用你保存的阅读提示。" : "正在使用默认阅读提示，可以修改后保存。"); }
  catch (e) { reproMsg("reproPromptMsg", e.message, "err"); }
}
async function reproSavePrompt(reset) {
  try { const r = await post("/api/repro/prompts_save", reset ? { reset: true } : { prompt: $("reproPrompt").value });
    $("reproPrompt").value = r.current; reproMsg("reproPromptMsg", reset ? "已恢复默认阅读提示。" : "已保存为你的阅读提示（存在本机）。", "ok"); REPRO.previewKey = ""; }
  catch (e) { reproMsg("reproPromptMsg", e.message, "err"); }
}
function reproPreviewKey() { return [$("reproPrompt").value, $("reproBudget").value, (REPRO.pages || []).length].join("\u0001"); }
async function reproPreview() {
  const btn = $("reproPreviewBtn");
  if (!REPRO.pages) { reproMsg("reproExtractMsg", "请先完成 ①。", "err"); return; }
  busy(btn, $("reproExtractMsg"), "正在本机筛选要发送的章节……");
  try {
    const r = await post("/api/repro/extract", { pages: REPRO.pages, mode: "preview", budget: numOpt("reproBudget", 24000), prompt: $("reproPrompt").value });
    btn.disabled = false; REPRO.preview = r; REPRO.previewKey = reproPreviewKey();
    const out = $("reproPreviewOut"); out.innerHTML = "";
    out.append(el("p", { class: "small" }, `将发送 ${r.sections.length} 段、${r.chars.toLocaleString()} 字（全文 ${r.total_chars.toLocaleString()} 字），` +
      `估计输入约 ${r.est_tokens_in.toLocaleString()} token、输出不超过约 ${r.est_tokens_out.toLocaleString()} token。同样的内容第二次不会再花 token（本机缓存）。`));
    out.append(table(["发送的部分", "类型", "页", "原字数", "发送字数"], r.sections.map(s => [s.title + (s.truncated ? "（截断）" : ""), reproKindName(s.kind), s.page, s.chars, s.sent_chars]), { left: 2 }));
    if (r.skipped && r.skipped.length) out.append(el("p", { class: "small" }, "不发送：" + r.skipped.slice(0, 20).map(s => `${s.title}（${reproKindName(s.kind)}）`).join("、")));
    const det = el("details"); det.append(el("summary", {}, "查看要发送的文字"), el("div", { class: "repro-box" }, r.text)); out.append(det);
    $("reproSendBtn").disabled = false;
    reproMsg("reproExtractMsg", "确认无误后按“发送给 AI 提取”。", "ok");
  } catch (e) { fail(btn, $("reproExtractMsg"), e); }
}
async function reproExtract(useAi) {
  const btn = useAi ? $("reproSendBtn") : $("reproRulesBtn");
  if (!REPRO.pages) { reproMsg("reproExtractMsg", "请先完成 ①。", "err"); return; }
  if (useAi && REPRO.previewKey !== reproPreviewKey()) { reproMsg("reproExtractMsg", "提示或字数上限改过了：请先按“预览要发送的内容”再发送。", "warn"); $("reproSendBtn").disabled = true; return; }
  busy(btn, $("reproExtractMsg"), useAi ? "正在请 AI 读论文（用你自己的密钥）……" : "正在按规则提取……");
  try {
    const body = { pages: REPRO.pages, mode: useAi ? "ai" : "rules" };
    if (useAi) { body.budget = numOpt("reproBudget", 24000); body.prompt = $("reproPrompt").value; }
    const r = await post("/api/repro/extract", body);
    btn.disabled = false;
    REPRO.extraction = r.extraction; REPRO.source = r.source; REPRO.plan = null; REPRO.result = null; REPRO.compare = null;
    let msg = r.notice || "";
    if (r.cached) msg = "（用的是本机缓存，没有再花 token）" + msg;
    reproMsg("reproExtractMsg", (r.ai_error ? r.ai_error + " " : "") + msg, r.ai_error ? "warn" : "ok");
    if (r.raw) { const out = $("reproPreviewOut"); const det = el("details"); det.append(el("summary", {}, "AI 的原始回复（前 3000 字）"), el("div", { class: "repro-box" }, r.raw)); out.append(det); }
    reproRenderForm(); reproStep(2);
    $("reproP3").classList.remove("repro-hidden");
    $("reproP3").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) { fail(btn, $("reproExtractMsg"), e); }
}

// ---------------------------------------------------------------- ③ 核对提取结果
function reproSection(title, ref) {
  const d = el("div", { class: "repro-sec" }), h = el("h3");
  h.append(el("span", {}, title), reproRefTag(ref)); d.append(h); return d;
}
function reproRenderForm() {
  const box = $("reproForm"); box.innerHTML = "";
  const x = REPRO.extraction; if (!x) return;
  // 论文信息
  let s = reproSection("论文信息");
  let row = el("div", { class: "repro-row" });
  row.append(reproField("题目", reproBind(el("input", { type: "text" }), x.meta, "title"), "repro-wide"),
    reproField("作者", reproBind(el("input", { type: "text" }), x.meta, "authors")),
    reproField("年份", reproBind(el("input", { type: "number", min: "1900", max: "2100" }), x.meta, "year", "int")));
  s.append(row); row = el("div", { class: "repro-row" });
  row.append(reproField("期刊/会议", reproBind(el("input", { type: "text" }), x.meta, "venue")),
    reproField("DOI", reproBind(el("input", { type: "text" }), x.meta, "doi")),
    reproField("arXiv 编号", reproBind(el("input", { type: "text" }), x.meta, "arxiv")));
  s.append(row); box.append(s);
  // 数据结构
  const ds = x.data_structure;
  s = reproSection("数据结构", ds.ref); row = el("div", { class: "repro-row" });
  row.append(reproField("类型", reproBind(reproSelect([["", "未说明"], ["univariate", "单变量"], ["multivariate", "多元"]], ds.type), ds, "type", "nullable")),
    reproField("维数 p", reproBind(el("input", { type: "number", min: "1", max: "20" }), ds, "p", "int")),
    reproField("子组大小 n", reproBind(el("input", { type: "number", min: "1" }), ds, "subgroup_n", "int")),
    reproField("分布", reproBind(reproSelect([["", "未说明"], ["normal", "正态"], ["t", "t 分布"], ["gamma", "伽马"], ["lognormal", "对数正态"], ["other", "其他"]], ds.distribution), ds, "distribution", "nullable")),
    reproField("自由度", reproBind(el("input", { type: "number", min: "2.1", step: "any" }), ds, "df", "num")),
    reproField("自相关", reproBind(reproSelect([["", "未说明"], ["none", "无"], ["ar1", "AR(1)"], ["other", "其他"]], ds.autocorrelation), ds, "autocorrelation", "nullable")),
    reproField("φ", reproBind(el("input", { type: "number", min: "-0.99", max: "0.99", step: "any" }), ds, "phi", "num")));
  s.append(row); box.append(s);
  // 研究内容
  s = reproSection("创新点与方法概述");
  const ctb = el("textarea", { class: "repro-text", style: "min-height:60px" }); ctb.value = (x.contributions || []).join("\n");
  ctb.addEventListener("input", () => { x.contributions = ctb.value.split("\n").map(t => t.trim()).filter(Boolean); });
  s.append(reproField("创新点（每行一条）", ctb, "repro-wide"));
  s.append(reproField("方法概述", reproBind(el("textarea", { class: "repro-text", style: "min-height:60px" }), x, "method_summary"), "repro-wide"));
  box.append(s);
  // 统计量
  const st = x.statistic;
  s = reproSection("统计量", st.ref); row = el("div", { class: "repro-row" });
  row.append(reproField("名称", reproBind(el("input", { type: "text" }), st, "name"), "repro-wide"),
    reproField("对应的图", reproBind(reproSelect([["", "未说明"]].concat(REPRO_FAMILIES), st.chart_family), st, "chart_family", "nullable")));
  s.append(row);
  s.append(reproField("公式（LaTeX）", reproBind(el("textarea", { class: "repro-text", style: "min-height:50px" }), st, "latex"), "repro-wide"));
  s.append(reproField("递推说明（能用 numpy 实现的描述；自定义统计量时交给 AI 起草）", reproBind(el("textarea", { class: "repro-text", style: "min-height:60px" }), st, "numpy_description"), "repro-wide"));
  box.append(s);
  // 控制限
  const cl = x.control_limit;
  s = reproSection("控制限", cl.ref); row = el("div", { class: "repro-row" });
  row.append(reproField("怎么定", reproBind(reproSelect([["unknown", "未说明"], ["constant", "固定常数（h 或 L）"], ["arl0_calibrated", "按目标 ARL₀ 模拟校准"], ["asymptotic", "渐近分布"]], cl.type), cl, "type")),
    reproField("目标 ARL₀", reproBind(el("input", { type: "number", min: "2", step: "any" }), cl, "target_arl0", "num")),
    reproField("控制限数值", reproBind(el("input", { type: "number", min: "0", step: "any" }), cl, "value", "num")));
  s.append(row); box.append(s);
  // 模拟设置
  const sim = x.simulation;
  s = reproSection("模拟设置", sim.ref); row = el("div", { class: "repro-row" });
  row.append(reproField("偏移类型", reproBind(reproSelect([["", "未说明"], ["mean_shift", "均值阶跃偏移"], ["sd_scale", "标准差 ×(1+δ)"], ["variance_scale", "方差 ×(1+δ)"], ["drift", "线性漂移"], ["other", "其他"]], sim.shift_type), sim, "shift_type", "nullable")),
    reproField("偏移单位", reproBind(reproSelect([["", "未说明"], ["sigma", "单个观测的 σ"], ["sigma_xbar", "子组均值的标准误"], ["mahalanobis", "马氏距离"], ["other", "其他"]], sim.shift_unit), sim, "shift_unit", "nullable")),
    reproField("重复次数", reproBind(el("input", { type: "number", min: "1" }), sim, "replications", "int")),
    reproField("ARL 类型", reproBind(reproSelect([["unknown", "未说明"], ["zero_state", "零态"], ["steady_state", "稳态"]], sim.arl_measure), sim, "arl_measure")),
    reproField("稳态 τ", reproBind(el("input", { type: "number", min: "1" }), sim, "tau", "int")),
    reproField("在控参数", reproBind(reproSelect([["", "未说明"], ["true", "已知"], ["false", "Phase I 估计"]], sim.parameters_known === null || sim.parameters_known === undefined ? "" : String(sim.parameters_known)), sim, "parameters_known", "bool")));
  s.append(row);
  s.append(reproField("偏移量（逗号分隔；表格里的偏移会自动并入）", reproBind(el("input", { type: "text" }), sim, "shift_sizes", "list"), "repro-wide"));
  s.append(reproField("在控过程描述", reproBind(el("input", { type: "text" }), sim, "in_control"), "repro-wide"));
  box.append(s);
  // 控制图
  s = reproSection("参与比较的控制图（表格的列名要能对上这里的名称）");
  const cbox = el("div"); s.append(cbox); reproChartsTable(cbox);
  box.append(s);
  // 报告的表格
  s = reproSection("论文报告的表格（行 = 偏移量，列 = 控制图）");
  const tbox = el("div", { id: "reproTables" }); s.append(tbox); box.append(s); reproTablesRender(tbox);   // 先放进页面再画，并直接传容器：按编号找这个框，没放进去就找不到，表格一直不显示
  const addT = el("button", { class: "btn-small" }, "+ 添加表格");
  addT.onclick = () => { x.reported_tables.push({ id: "T" + (x.reported_tables.length + 1), caption: "", measure: "ARL", charts: x.charts.map(c => c.label).slice(0, 4).concat(x.charts.length ? [] : ["EWMA"]), deltas: [0, 0.5, 1], values: [[null], [null], [null]].map(() => (x.charts.length ? x.charts.slice(0, 4) : [0]).map(() => null)), ref: "" }); reproTablesRender(); reproDirty(); };
  s.append(addT); box.append(s);
  // 实证与备注
  s = reproSection("实证数据与备注", x.empirical_data.ref);
  s.append(reproField("实证数据及处理方式", reproBind(el("textarea", { class: "repro-text", style: "min-height:50px" }), x.empirical_data, "description"), "repro-wide"));
  const nt = el("textarea", { class: "repro-text", style: "min-height:50px" }); nt.value = (x.notes || []).join("\n");
  nt.addEventListener("input", () => { x.notes = nt.value.split("\n").map(t => t.trim()).filter(Boolean); });
  s.append(reproField("复现时要注意的细节（每行一条）", nt, "repro-wide"));
  box.append(s);
}
function reproChartsTable(box) {
  const x = REPRO.extraction;
  const draw = () => {
    box.innerHTML = "";
    const t = el("table", { class: "repro-grid" }), hr = el("tr");
    ["列名 / 名称", "图的类型", "λ", "k", "h", "L", "控制限", "本文方法", "出处", ""].forEach(h => hr.append(el("th", {}, h)));
    t.append(hr);
    x.charts.forEach((c, i) => {
      c.params = c.params || {};
      const tr = el("tr");
      const cell = (node) => { const td = el("td"); td.append(node); tr.append(td); };
      const lab = reproBind(el("input", { type: "text", style: "width:150px;text-align:left" }), c, "label"); cell(lab);
      cell(reproBind(reproSelect([["", "?"]].concat(REPRO_FAMILIES), c.family), c, "family", "nullable"));
      cell(reproBind(el("input", { type: "number", step: "any" }), c.params, "lambda", "num"));
      cell(reproBind(el("input", { type: "number", step: "any" }), c.params, "k", "num"));
      cell(reproBind(el("input", { type: "number", step: "any" }), c, "h", "num"));
      cell(reproBind(el("input", { type: "number", step: "any" }), c, "L", "num"));
      cell(reproBind(reproSelect([["steady", "稳态"], ["time", "时变"]], c.limits || "steady"), c, "limits"));
      cell(reproBind(el("input", { type: "checkbox" }), c, "proposed"));
      cell(reproBind(el("input", { type: "text", style: "width:70px" }), c, "ref"));
      const del = iconButton("close", { class: "rowx", title: "删除这张图" });
      del.onclick = () => { x.charts.splice(i, 1); draw(); reproDirty(); }; cell(del);
      t.append(tr);
    });
    box.append(t);
    const add = el("button", { class: "btn-small" }, "+ 添加控制图");
    add.onclick = () => { x.charts.push({ label: "EWMA", family: "ewma", params: { lambda: 0.1 }, h: null, L: null, limits: "steady", proposed: false, ref: "" }); draw(); reproDirty(); };
    box.append(add);
    box.append(el("p", { class: "small" }, "EWMA、Shewhart 填 L（σ 的倍数，例如 2.814、3）；CUSUM、MEWMA、MCUSUM、T² 填 h（统计量尺度）。留空时按目标 ARL₀ 校准。"));
  };
  draw();
}
// boxIn：第一次画表单时容器还没挂到页面上，按 id 找不到，由调用方直接传进来（以前这时表格一张都画不出来，g2 F0352）
function reproTablesRender(boxIn) {
  const box = boxIn || $("reproTables"); if (!box) return; box.innerHTML = "";
  const x = REPRO.extraction;
  if (!x.reported_tables.length) box.append(el("p", { class: "small" }, "没有找到论文的数值表：可以按“+ 添加表格”手动录入要对照的格子。"));
  x.reported_tables.forEach((tb, ti) => {
    const wrap = el("div", { class: "repro-sec" });
    const row = el("div", { class: "repro-row" });
    row.append(reproField("表格编号", reproBind(el("input", { type: "text" }), tb, "id")),
      reproField("表题", reproBind(el("input", { type: "text" }), tb, "caption"), "repro-wide"),
      reproField("指标", reproBind(reproSelect([["ARL", "ARL"], ["SDRL", "SDRL"], ["other", "其他"]], tb.measure), tb, "measure")),
      reproField("出处", reproBind(el("input", { type: "text" }), tb, "ref")));
    wrap.append(row);
    const g = el("table", { class: "repro-grid" }), hr = el("tr");
    hr.append(el("th", {}, "δ \\ 图"));
    tb.charts.forEach((lb, j) => { const th = el("th"); const inp = el("input", { type: "text" }); inp.value = lb;
      inp.addEventListener("input", () => { tb.charts[j] = inp.value; reproDirty(); }); th.append(inp); hr.append(th); });
    g.append(hr);
    tb.deltas.forEach((d, i) => {
      const tr = el("tr"), td0 = el("td", { class: "repro-d" }), di = el("input", { type: "text" }); di.value = d;
      di.addEventListener("input", () => { const v = reproNum(di.value); reproMark(di, v !== null); if (v !== null) { tb.deltas[i] = v; reproDirty(); } });
      td0.append(di); tr.append(td0);
      tb.charts.forEach((_, j) => {
        const td = el("td"), inp = el("input", { type: "text" });
        const v = (tb.values[i] || [])[j]; inp.value = v === null || v === undefined ? "" : v;
        inp.addEventListener("input", () => { tb.values[i] = tb.values[i] || []; const v = reproNum(inp.value);
          reproMark(inp, v !== null || String(inp.value).trim() === ""); tb.values[i][j] = v; reproDirty(); });
        td.append(inp); tr.append(td);
      });
      g.append(tr);
    });
    wrap.append(g);
    const act = el("div", { class: "repro-actions" });
    const mk = (label, fn) => { const b = el("button", { class: "btn-small" }, label); b.onclick = () => { fn(); reproTablesRender(); reproDirty(); }; act.append(b); };
    mk("+ 行", () => { tb.deltas.push((tb.deltas[tb.deltas.length - 1] || 0) + 0.5); tb.values.push(tb.charts.map(() => null)); });
    mk("− 末行", () => { if (tb.deltas.length > 1) { tb.deltas.pop(); tb.values.pop(); } });
    mk("+ 列", () => { tb.charts.push("列" + (tb.charts.length + 1)); tb.values.forEach(r => r.push(null)); });
    mk("− 末列", () => { if (tb.charts.length > 1) { tb.charts.pop(); tb.values.forEach(r => r.pop()); } });
    mk("转置", () => {
      // 把“行 = 图、列 = 偏移”的表转成“行 = 偏移、列 = 图”：原列名当作偏移量
      const nd = tb.charts.map(reproNum), nc = tb.deltas.map(String);
      if (nd.some(v => v === null)) { reproMsg("reproPlanMsg", "转置需要现在的列名都是数字（偏移量）。", "err"); return; }
      const nv = nd.map((_, j) => tb.deltas.map((__, i) => (tb.values[i] || [])[j] ?? null));
      tb.deltas = nd; tb.charts = nc; tb.values = nv;
    });
    mk("删除这张表", () => { x.reported_tables.splice(ti, 1); });
    wrap.append(act);
    box.append(wrap);
  });
}

// ---------------------------------------------------------------- ④ 复现方案
function reproOptions() {
  const o = REPRO.options;
  o.precision = $("reproPrecision").value; o.seed = numOpt("reproSeed", 20261214);
  o.tolerance_pct = numOpt("reproTol", 5);
  const su = $("reproShiftUnit").value; if (su) o.shift_unit = su; else delete o.shift_unit;
  return o;
}
async function reproMakePlan() {
  const btn = $("reproPlanBtn");
  if (!REPRO.extraction) { reproMsg("reproPlanMsg", "请先完成 ②。", "err"); return; }
  busy(btn, $("reproPlanMsg"), "正在生成复现方案……");
  try {
    const r = await post("/api/repro/plan", { extraction: REPRO.extraction, options: reproOptions() });
    btn.disabled = false; REPRO.plan = r.plan; REPRO.result = null; REPRO.compare = null;
    const st = $("reproPlanStale"); if (st) st.classList.add("repro-hidden");
    reproMsg("reproPlanMsg", r.plan.ready ? "方案已生成：检查映射和假设后按“运行复现”。" : "还没有可以运行的图：请看下面每张图的说明。", r.plan.ready ? "ok" : "warn");
    reproRenderPlan(); reproStep(4);
    $("reproP4").classList.remove("repro-hidden");
  } catch (e) { fail(btn, $("reproPlanMsg"), e); }
}
function reproRenderPlan() {
  const out = $("reproPlanOut"); out.innerHTML = "";
  const p = REPRO.plan; if (!p) return;
  out.append(table(["项目", "设置"], p.table, { left: 2 }));
  // 每张图：控制限方式、h、自定义统计量
  out.append(el("h4", {}, "每张图的复现方式"));
  const t = el("table", { class: "repro-grid" }), hr = el("tr");
  ["论文里的图", "映射", "控制限方式", "h / L", "计算", "说明"].forEach(h => hr.append(el("th", {}, h))); t.append(hr);
  p.charts.forEach((c, i) => {
    const tr = el("tr"), td = (n) => { const d = el("td"); if (n instanceof Node) d.append(n); else d.textContent = n ?? "—"; tr.append(d); };
    td(c.label);
    td({ builtin: "内置图", custom: "自定义统计量", custom_needed: "需要自定义", unsupported: "不能复现" }[c.status] || c.status);
    const ms = reproSelect([["paper", "用论文的控制限"], ["calibrate", "按目标 ARL₀ 校准"]], c.limit_mode);
    ms.onchange = () => { REPRO.options.limit_modes = REPRO.options.limit_modes || {}; REPRO.options.limit_modes[i] = ms.value; reproMakePlan(); };
    td(ms);
    const hi = el("input", { type: "number", step: "any", style: "width:80px" }); hi.value = c.h ?? "";
    hi.onchange = () => { REPRO.options.h_overrides = REPRO.options.h_overrides || {}; const v = reproNum(hi.value); if (v) REPRO.options.h_overrides[i] = v; else delete REPRO.options.h_overrides[i]; reproMakePlan(); };
    td(hi);
    td({ markov: "马尔可夫链", monte_carlo: "蒙特卡洛" }[c.method] || "—");
    td(c.why || "");
    t.append(tr);
  });
  out.append(t);
  // 需要自定义统计量的图
  (p.custom_requests || []).forEach(cr => out.append(reproCustomBox(cr)));
  // 表格列 → 图
  const tabs = Object.keys(p.columns || {});
  if (tabs.length) {
    out.append(el("h4", {}, "表格的列对应哪张图"));
    tabs.forEach(tid => {
      const row = el("div", { class: "repro-row" });
      row.append(el("span", { class: "small" }, tid + "："));
      Object.entries(p.columns[tid]).forEach(([lb, ci]) => {
        const s = reproSelect([["", "（不对照）"]].concat(p.charts.map((c, k) => [String(k), c.label])), ci === null || ci === undefined ? "" : String(ci));
        s.onchange = () => { p.columns[tid][lb] = s.value === "" ? null : Number(s.value); };
        row.append(reproField(lb, s));
      });
      out.append(row);
    });
  }
  // 假设清单
  out.append(el("h4", {}, "控制台补的假设（论文没写清的地方）"));
  out.append(reproAssumptions(p.assumptions));
  const e = p.estimate;
  const est = el("p", { class: e.too_big ? "msg err" : "small" }, `预计约 ${e.seconds} 秒：${e.cells} 个格子，其中 ${e.markov_charts} 张图用马尔可夫链（几乎不花时间）。` + (e.too_big ? "工作量超过上限，请把精度调低或减少偏移点。" : ""));
  out.append(est);
  $("reproRunBtn").disabled = !p.ready || e.too_big;
}
function reproAssumptions(list) {
  const ul = el("ul", { class: "repro-assume" });
  (list || []).forEach(a => { const li = el("li"); li.append(el("span", {}, zhEnObj(a)), el("span", { class: "repro-where" }, tr("在哪里改：") + tr(a.where))); ul.append(li); });
  if (!(list || []).length) ul.append(el("li", {}, "没有需要补的假设。"));
  return ul;
}
function reproCustomBox(cr) {
  const box = el("div", { class: "repro-sec" });
  box.append(el("h3", {}, "“" + cr.label + "”需要自定义统计量"));
  box.append(el("p", { class: "small" }, "控制台没有对应的内置图。可以让 AI 按下面的描述生成公式和代码（用你自己的密钥，只有点了才调用），或在上方“定义新统计量”里自己写公式/代码，保存后把编号（custom_ 开头）填在这里。"));
  const ta = el("textarea", { class: "repro-text", style: "min-height:90px" }); ta.value = cr.ai_draft_request.description; box.append(ta);
  const row = el("div", { class: "repro-row" });
  const idIn = el("input", { type: "text", placeholder: "custom_0123456789" });
  const cur = (REPRO.options.custom_methods || {})[cr.chart_index]; if (cur) idIn.value = cur;
  row.append(reproField("已保存的自定义统计量编号", idIn));
  box.append(row);
  const act = el("div", { class: "repro-actions" });
  const use = el("button", { class: "btn-small" }, "用这个编号");
  use.onclick = () => { REPRO.options.custom_methods = REPRO.options.custom_methods || {}; if (idIn.value.trim()) REPRO.options.custom_methods[cr.chart_index] = idIn.value.trim(); else delete REPRO.options.custom_methods[cr.chart_index]; reproMakePlan(); };
  const ai = el("button", { class: "btn-small" }, "让 AI 起草统计量");
  const msg = el("div", { class: "msg" }), out = el("div");
  ai.onclick = async () => {
    busy(ai, msg, "正在请 AI 写公式和代码并在本机试运行（不通过会自动修改，最多 3 轮）……");
    try {
      const r = await post("/api/method/ai_generate", { description: ta.value, dim: cr.ai_draft_request.dim });
      ai.disabled = false; out.innerHTML = "";
      if (r.status === "not_configured") {
        msg.className = "msg warn"; msg.textContent = r.message + "（配置表单在上方“定义新统计量”里。）"; return;
      }
      msg.className = "msg " + (r.validation.ok ? "ok" : "warn");
      msg.textContent = r.validation.ok ? "代码通过试运行。检查后按“保存到控制图库并使用”。" : (r.note || "代码没有通过试运行。");
      if (r.draft.latex && r.draft.latex.length && typeof methodTexHtml === "function") {
        const f = el("div", { class: "repro-box" }); f.innerHTML = methodTexHtml(r.draft.latex); out.append(f);
      }
      let code;
      if (typeof methodCodeView === "function") { const v = methodCodeView(r.draft.text); code = v.textarea; out.append(v.box); }
      else { code = el("textarea", { class: "repro-text" }); code.value = r.draft.text; out.append(code); }
      if ((r.draft.params || []).length) out.append(el("p", { class: "small" }, "参数：" + r.draft.params.map(p => `${p.name} = ${p.default}` + (p.label ? `（${p.label}）` : "")).join("；")));
      if (r.explanation) out.append(el("div", { class: "repro-box" }, r.explanation));
      const save = el("button", { class: "primary" }, "保存到控制图库并使用");
      save.onclick = async () => {
        try {
          const body = { kind: "code", text: code.value, params: r.draft.params, direction: r.draft.direction, dim: r.draft.dim,
            name: (r.draft.name || cr.label).slice(0, 60), description: r.draft.description, formula_tex: r.draft.latex || [] };
          const sv = await post("/api/method/save", body);
          REPRO.options.custom_methods = REPRO.options.custom_methods || {};
          REPRO.options.custom_methods[cr.chart_index] = sv.chart_spec.method;
          idIn.value = sv.chart_spec.method; reproMakePlan();
        } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
      };
      const a2 = el("div", { class: "repro-actions" }); a2.append(save); out.append(a2);
    } catch (e) { fail(ai, msg, e); }
  };
  act.append(use, ai); box.append(act, msg, out);
  return box;
}

// ---------------------------------------------------------------- ⑤ 运行与对比
async function reproRun() {
  const btn = $("reproRunBtn");
  if (!REPRO.plan) return;
  busy(btn, $("reproRunMsg"), `正在重算（预计约 ${REPRO.plan.estimate.seconds} 秒）……`);
  try {
    const r = await post("/api/repro/run", { plan: REPRO.plan, extraction: REPRO.extraction, tolerance_pct: numOpt("reproTol", 5) });
    btn.disabled = false; REPRO.result = r.result; REPRO.compare = r.compare;
    reproMsg("reproRunMsg", `完成，用时 ${r.result.seconds} 秒。` + (r.result.skipped.length ? "没有运行：" + r.result.skipped.map(s => `${s.label}（${s.why}）`).join("；") : ""), r.result.skipped.length ? "warn" : "ok");
    reproRenderResults(); reproStep(5);
    $("reproP5").classList.remove("repro-hidden");
    $("reproP5").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) { fail(btn, $("reproRunMsg"), e); }
}
async function reproRecompare() {
  if (!REPRO.result) return;
  try {
    const r = await post("/api/repro/compare", { extraction: REPRO.extraction, plan: REPRO.plan, result: REPRO.result, tolerance_pct: numOpt("reproTol2", 5) });
    REPRO.compare = r.compare; reproRenderResults();
  } catch (e) { reproMsg("reproRunMsg", e.message, "err"); }
}
function reproInterp(interp) {
  const lang = (typeof LANG !== "undefined" && LANG === "en") ? "en" : "zh";
  const d = interp[lang] || interp.zh;
  const box = el("div", { class: "repro-interp " + (interp.level || "info") });
  box.append(el("div", { style: "font-weight:600" }, d.headline));
  const sec = (title, items) => {
    if (!items || !items.length) return;
    box.append(el("h4", {}, title)); const ul = el("ul");
    items.forEach(it => ul.append(el("li", {}, Array.isArray(it) ? it[1] : it))); box.append(ul);
  };
  sec(lang === "en" ? "Checks" : "判断依据", d.checks); sec(lang === "en" ? "Findings" : "主要发现", d.findings);
  sec(lang === "en" ? "Cautions" : "注意事项", d.cautions); sec(lang === "en" ? "Next steps" : "下一步建议", d.next);
  return box;
}
function reproFmt(v) { if (v === null || v === undefined) return "—"; return Math.abs(v) >= 100 ? v.toFixed(1) : v.toFixed(2); }
function reproRenderResults() {
  const out = $("reproResults"); out.innerHTML = "";
  const c = REPRO.compare;
  if (!c) { out.append(el("p", { class: "small" }, "没有对照结果。")); return; }
  out.append(reproInterp(c.interpretation));
  c.tables.forEach(t => {
    out.append(el("h4", {}, `${t.id}${t.caption ? "：" + t.caption : ""}`));
    const g = el("table", { class: "repro-cmp" }), h1 = el("tr"), h2 = el("tr");
    h1.append(el("th", { rowspan: "2" }, "δ"));
    t.charts.forEach(lb => h1.append(el("th", { colspan: "3" }, lb)));
    t.charts.forEach(() => { h2.append(el("th", {}, "论文"), el("th", {}, "复现 ± SE"), el("th", {}, "相对差")); });
    g.append(h1, h2);
    t.rows.forEach(r => {
      const tr = el("tr"); tr.append(el("td", {}, String(r.delta)));
      r.cells.forEach(cell => {
        const cls = cell.status !== "ok" ? "repro-na" : (cell.flag ? "repro-bad" : "repro-ok");
        const tip = cell.flag ? "可能原因：\n" + (cell.hints || []).join("\n") : (cell.threshold ? `阈值 ${reproFmt(cell.threshold)}` : "");
        tr.append(el("td", {}, reproFmt(cell.reported)));
        const rep = cell.reproduced === null ? (cell.status === "not_run" ? "未运行" : "—") : reproFmt(cell.reproduced) + (cell.exact ? "" : " ± " + reproFmt(cell.se_reproduced));
        tr.append(el("td", { class: cls, title: tip }, rep));
        tr.append(el("td", { class: cls, title: tip }, cell.rel_diff === null || cell.rel_diff === undefined ? "—" : (100 * cell.rel_diff).toFixed(1) + "%"));
      });
      g.append(tr);
    });
    out.append(g);
  });
  out.append(el("p", { class: "small" }, "红色格子：|复现 − 论文| 超过 max(2·SE, 容差%, 论文数值的舍入误差)；把鼠标停在格子上可看可能原因。马尔可夫链的格子没有 ± SE。"));
  if (c.curves && c.curves.length) out.append(figure("论文与复现的 ARL 曲线", reproCurveSvg(c.curves)));
  if (c.hints && c.hints.length) {
    out.append(el("h4", {}, "差异的可能原因"));
    const ul = el("ul"); c.hints.forEach(h => ul.append(el("li", {}, h))); out.append(ul);
  }
  out.append(el("h4", {}, "控制台补的假设（改后重跑）"));
  out.append(reproAssumptions(c.assumptions));
  const row = el("div", { class: "repro-row" });
  const tol = el("input", { id: "reproTol2", type: "number", min: "0.1", max: "100", step: "0.5" }); tol.value = c.summary.tolerance_pct;
  row.append(reproField("对照容差（%）", tol));
  out.append(row);
  const act = el("div", { class: "repro-actions" });
  const rb = el("button", { class: "btn-small" }, "按新容差重新对照"); rb.onclick = reproRecompare;
  const ex = el("button", { class: "btn-small" }, "导出 CSV 和 JSON 复现记录"); ex.onclick = reproExport;
  const cd = el("button", { class: "btn-small" }, "生成知识卡片"); cd.onclick = reproCard;
  act.append(rb, ex, cd); out.append(act);
  out.append(el("div", { id: "reproExportMsg", class: "msg" }), el("div", { id: "reproCardOut" }));
}
function reproCurveSvg(curves) {
  const W = 760, H = 300, L = 56, R = 150, T = 12, B = 34;
  const pts = []; curves.forEach(c => c.points.forEach(p => { [p.reported, p.reproduced].forEach(v => { if (v > 0) pts.push(v); }); }));
  const ds = []; curves.forEach(c => c.points.forEach(p => ds.push(p.delta)));
  let lo = Math.log10(Math.max(0.5, Math.min(...pts))), hi = Math.log10(Math.max(...pts));
  if (!(hi > lo)) { hi = lo + 1; }
  lo = Math.floor(lo); hi = Math.ceil(hi);
  const dmin = Math.min(...ds), dmax = Math.max(...ds) === dmin ? dmin + 1 : Math.max(...ds);
  const X = d => L + (W - L - R) * (d - dmin) / (dmax - dmin), Y = v => T + (H - T - B) * (1 - (Math.log10(v) - lo) / (hi - lo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  for (let k = lo; k <= hi; k++) {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(10 ** k), y2: Y(10 ** k), stroke: "#eef2ef" }));
    const t = svgEl("text", { x: L - 6, y: Y(10 ** k) + 4, "text-anchor": "end" }); t.textContent = String(10 ** k); svg.append(t);
  }
  [...new Set(ds)].sort((a, b) => a - b).forEach(d => { const t = svgEl("text", { x: X(d), y: H - B + 15, "text-anchor": "middle" }); t.textContent = d; svg.append(t); });
  const xl = svgEl("text", { x: (L + W - R) / 2, y: H - 4, "text-anchor": "middle" }); xl.textContent = "δ"; svg.append(xl);
  const yl = svgEl("text", { x: 12, y: T + 10 }); yl.textContent = "ARL（对数）"; svg.append(yl);
  curves.forEach((c, i) => {
    const col = color(i);
    const path = (key, dash) => {
      const p = c.points.filter(q => q[key] > 0);
      if (!p.length) return;
      svg.append(svgEl("path", { d: p.map((q, k) => `${k ? "L" : "M"}${X(q.delta).toFixed(1)},${Y(q[key]).toFixed(1)}`).join(""), fill: "none", stroke: col, "stroke-width": 1.6, "stroke-dasharray": dash || "" }));
      p.forEach(q => svg.append(key === "reported" ? svgEl("rect", { x: X(q.delta) - 3, y: Y(q[key]) - 3, width: 6, height: 6, fill: "#fff", stroke: col })
        : svgEl("circle", { cx: X(q.delta), cy: Y(q[key]), r: 3, fill: q.flag ? "var(--bad)" : col })));
    };
    path("reported", "5 3"); path("reproduced");
    const ly = T + 14 + i * 34;
    const t1 = svgEl("text", { x: W - R + 10, y: ly, class: "lbl", fill: col }); t1.textContent = c.label.slice(0, 22); svg.append(t1);
    const t2 = svgEl("text", { x: W - R + 10, y: ly + 14 }); t2.textContent = "虚线□ 论文；实线● 复现"; svg.append(t2);
  });
  return svg;
}
async function reproExport() {
  try {
    const r = await post("/api/repro/export", { extraction: REPRO.extraction, plan: REPRO.plan, result: REPRO.result, compare: REPRO.compare });
    const a = await reproDownload(r.csv.text, r.csv.filename, "text/csv;charset=utf-8");
    const b = await reproDownload(r.json.text, r.json.filename, "application/json");
    const both = a && a.ok && b && b.ok;
    const say = (x) => (typeof saveResultText === "function" ? saveResultText(x) : "");
    reproMsg("reproExportMsg", (both ? tr("CSV 和 JSON 都已保存（含种子、设置和假设）。") : "") + "CSV：" + say(a) + " JSON：" + say(b)
      + (r.saved ? " " + tr("本机也存了一份：") + r.saved : ""), both ? "ok" : (a && a.cancelled) || (b && b.cancelled) ? "" : "err");
  } catch (e) { reproMsg("reproExportMsg", e.message, "err"); }
}
async function reproCard() {
  const out = $("reproCardOut"); out.innerHTML = "";
  try {
    const r = await post("/api/repro/card", { extraction: REPRO.extraction, plan: REPRO.plan, compare: REPRO.compare });
    REPRO.card = r;
    out.append(el("p", { class: "small" }, "按知识卡片模板起草（控制台自己的话 + 抽取结果；没写的写“文中未说明”）。可以直接修改，然后保存到知识库目录：" + r.dir));
    const ta = el("textarea", { class: "repro-text", style: "min-height:260px" }); ta.value = r.markdown; out.append(ta);
    const ow = el("label", { class: "repro-chk" }); const oc = el("input", { type: "checkbox" });
    ow.append(oc, document.createTextNode("覆盖已有卡片")); out.append(ow);
    if (r.exists) out.append(el("p", { class: "msg warn" }, "知识库里已经有同名卡片（" + r.filename + "）。"));
    const sv = el("button", { class: "primary" }, "保存到知识库"), msg = el("div", { class: "msg" });
    sv.onclick = async () => {
      try {
        const s = await post("/api/repro/card", { markdown: ta.value, save: true, overwrite: oc.checked });
        msg.className = "msg " + (s.saved ? "ok" : "warn");
        msg.textContent = s.saved ? "已保存：" + s.path : (s.note || "没有保存。");
      } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
    };
    const a = el("div", { class: "repro-actions" }); a.append(sv); out.append(a, msg);
  } catch (e) { out.append(el("p", { class: "msg err" }, e.message)); }
}

// ---------------------------------------------------------------- 页面
function reproInit() {
  const box = $("reproBox");
  if (!box || REPRO_INITED) return;
  REPRO_INITED = true;
  reproStyle();
  box.innerHTML = "";
  const steps = el("div", { class: "repro-steps", id: "reproSteps" });
  ["① 读入文件", "② AI 读论文", "③ 核对提取结果", "④ 复现方案", "⑤ 运行与对比"].forEach(t => steps.append(el("span", {}, t)));
  box.append(steps);

  // ①（文件在方法设计页最上方上传）
  const p1 = el("div", { class: "panel", id: "reproP1" });
  p1.append(el("h2", {}, "① 读入文件"));
  p1.append(el("p", { class: "small" }, "论文文件在本页最上方的上传入口选择（PDF、Word、LaTeX、Markdown 或粘贴文字），只在本机读取文字，不会执行文件里的任何内容。" +
    "换一篇论文时回到上方重新选择文件，再按“复现这篇论文”。"));
  const a1 = el("div", { class: "repro-actions" });
  const back = el("button", { class: "btn-small" }, "换一个文件（回到上方）");
  back.onclick = () => { const u = $("methodUpload"); if (u) u.scrollIntoView({ behavior: "smooth", block: "start" }); };
  a1.append(el("span", { id: "reproFileName", class: "small" }), back); p1.append(a1);
  p1.append(el("div", { id: "reproTextMsg", class: "msg" }), el("div", { id: "reproTextOut" }));
  box.append(p1);

  // ②
  const p2 = el("div", { class: "panel repro-hidden", id: "reproP2" });
  p2.append(el("h2", {}, "② AI 读论文"));
  p2.append(el("p", { class: "small" }, "用你在“AI 助手”页配置的密钥，只把筛选后的章节发给你自己的 AI 接口；发送前先给你看发哪些部分、大约多少 token。不用 AI 也可以：按规则找控制图、参数和数字表，再由你补全。"));
  const det = el("details"); det.append(el("summary", {}, "阅读提示（可以修改，保存后下次沿用）"));
  const pr = el("textarea", { id: "reproPrompt", class: "repro-text", style: "min-height:220px" });
  pr.addEventListener("input", () => { $("reproSendBtn").disabled = true; });
  det.append(pr, el("p", { class: "small" }, "下面这段固定附加说明会自动加在提示后面（论文文字只当数据）："), el("div", { id: "reproGuard", class: "repro-box" }));
  const pa = el("div", { class: "repro-actions" });
  const ps = el("button", { class: "btn-small" }, "保存为我的提示"); ps.onclick = () => reproSavePrompt(false);
  const prs = el("button", { class: "btn-small" }, "恢复默认"); prs.onclick = () => reproSavePrompt(true);
  pa.append(ps, prs); det.append(pa, el("div", { id: "reproPromptMsg", class: "msg" }));
  p2.append(det);
  const row2 = el("div", { class: "repro-row" });
  const bud = el("input", { id: "reproBudget", type: "number", min: "2000", max: "80000", step: "1000", value: "24000" });
  bud.addEventListener("input", () => { $("reproSendBtn").disabled = true; });
  row2.append(reproField("最多发送的字数（越少越省 token）", bud)); p2.append(row2);
  const rl = el("label", { class: "repro-chk" }); const rc = el("input", { type: "checkbox", id: "reproRulesOnly" });
  rl.append(rc, document.createTextNode("不用 AI，只用规则提取")); p2.append(rl);
  const a2 = el("div", { class: "repro-actions" });
  const pvb = el("button", { id: "reproPreviewBtn", class: "btn-small" }, "预览要发送的内容"); pvb.onclick = reproPreview;
  const sb = el("button", { id: "reproSendBtn", class: "primary" }, "发送给 AI 提取"); sb.disabled = true; sb.onclick = () => reproExtract(true);
  const rb = el("button", { id: "reproRulesBtn", class: "primary repro-hidden" }, "按规则提取"); rb.onclick = () => reproExtract(false);
  rc.onchange = () => { [pvb, sb].forEach(b => b.classList.toggle("repro-hidden", rc.checked)); rb.classList.toggle("repro-hidden", !rc.checked); };
  a2.append(pvb, sb, rb); p2.append(a2);
  p2.append(el("div", { id: "reproExtractMsg", class: "msg" }), el("div", { id: "reproPreviewOut" }));
  box.append(p2);

  // ③
  const p3 = el("div", { class: "panel repro-hidden", id: "reproP3" });
  p3.append(el("h2", {}, "③ 核对提取结果"));
  p3.append(el("p", { class: "small" }, "逐项对照原文修改（每项旁边标了出处）。表格统一为“行 = 偏移量、列 = 控制图”；列名要和下面控制图的名称一致才能对照。"));
  p3.append(el("div", { id: "reproForm" }));
  box.append(p3);

  // ④
  const p4 = el("div", { class: "panel repro-hidden", id: "reproP4" });
  const p3act = el("div", { class: "repro-actions" });
  p4.append(el("h2", {}, "④ 复现方案"));
  const row4 = el("div", { class: "repro-row" });
  const fPrec = reproSelect([["fast", "快速（每个偏移 500 次）"], ["std", "标准（2000 次）"], ["fine", "精细（10000 次）"], ["paper", "按论文的重复次数"]], "std");
  const fUnit = reproSelect([["", "按提取结果"], ["sigma", "单个观测的 σ（乘 √n）"], ["sigma_xbar", "子组均值的标准误（不换算）"]], "");
  fPrec.id = "reproPrecision"; fUnit.id = "reproShiftUnit";
  row4.append(reproField("精度", fPrec),
    reproField("随机种子", el("input", { id: "reproSeed", type: "number", value: "20261214", min: "0" })),
    reproField("对照容差（%）", el("input", { id: "reproTol", type: "number", value: "5", min: "0.1", max: "100", step: "0.5" })),
    reproField("偏移单位（子组时）", fUnit));
  p4.append(row4);
  const plb = el("button", { id: "reproPlanBtn", class: "primary" }, "生成复现方案"); plb.onclick = reproMakePlan;
  const run = el("button", { id: "reproRunBtn", class: "primary" }, "运行复现"); run.disabled = true; run.onclick = reproRun;
  p3act.append(plb, run); p4.append(p3act);
  p4.append(el("p", { id: "reproPlanStale", class: "msg warn repro-hidden" }, "提取结果改过了：请重新生成方案。"));
  p4.append(el("div", { id: "reproPlanMsg", class: "msg" }), el("div", { id: "reproPlanOut" }), el("div", { id: "reproRunMsg", class: "msg" }));
  box.append(p4);
  // ③ 的按钮放在 ③ 末尾也有一份
  const go = el("button", { class: "primary" }, "保存修改并生成复现方案");
  go.onclick = () => { $("reproP4").classList.remove("repro-hidden"); reproStep(3); reproMakePlan(); $("reproP4").scrollIntoView({ behavior: "smooth", block: "start" }); };
  const a3 = el("div", { class: "repro-actions" }); a3.append(go); p3.append(a3);

  // ⑤
  const p5 = el("div", { class: "panel repro-hidden", id: "reproP5" });
  p5.append(el("h2", {}, "⑤ 运行与对比"));
  p5.append(el("div", { id: "reproResults" }));
  box.append(p5);

  reproLoadPrompt();
}
if (typeof window !== "undefined") Object.assign(window, { reproInit, reproStartWith });

// 英文界面对照表（主程序把它合并进 i18n.js 的 I18N_DICT）
const REPRO_I18N = {
  "论文复现": "Paper reproduction",
  "① 上传 PDF 或粘贴文字": "① Upload a PDF or paste text", "① 读入文件": "① Read the file", "② AI 读论文": "② AI reads the paper",
  "③ 核对提取结果": "③ Review the extraction", "④ 复现方案": "④ Reproduction plan", "⑤ 运行与对比": "⑤ Run and compare",
  "PDF 只在本机读取文字，不会上传，也不会执行文件里的任何内容。扫描件或加密的 PDF 读不出文字时，请在 PDF 阅读器里复制论文文字粘贴到下面。":
    "The PDF is read locally only; nothing is uploaded and nothing in the file is executed. For scanned or encrypted PDFs, copy the text in a PDF reader and paste it below.",
  "选择 PDF（最大 30 MB）": "Choose a PDF (max 30 MB)", "重新读取 PDF": "Read the PDF again",
  "或把论文文字粘贴到这里（至少包含摘要、方法、模拟设置和 ARL 表格）……": "Or paste the paper text here (at least abstract, method, simulation settings and ARL tables)…",
  "使用粘贴的文字": "Use pasted text",
  "按标题切分出的章节（第 ② 步只发送摘要、方法、模拟和像表格的部分）：": "Sections found by heading (step ② sends only abstract, method, simulation and table-like parts):",
  "章节": "Section", "类型": "Type", "页": "Page", "字数": "Characters", "看看读出的文字（前 1500 字）": "Preview the extracted text (first 1500 characters)",
  "用你在“AI 助手”页配置的密钥，只把筛选后的章节发给你自己的 AI 接口；发送前先给你看发哪些部分、大约多少 token。不用 AI 也可以：按规则找控制图、参数和数字表，再由你补全。":
    "Uses the key you set on the AI assistant page and sends only the selected sections to your own AI endpoint; you see what is sent and the approximate token count first. Without AI, rules find charts, parameters and numeric tables for you to complete.",
  "阅读提示（可以修改，保存后下次沿用）": "Reading prompt (editable; saved for next time)",
  "下面这段固定附加说明会自动加在提示后面（论文文字只当数据）：": "This fixed note is always appended (the paper text is treated as data only):",
  "保存为我的提示": "Save as my prompt", "恢复默认": "Restore default", "最多发送的字数（越少越省 token）": "Maximum characters to send (fewer = fewer tokens)",
  "不用 AI，只用规则提取": "No AI, rules only", "预览要发送的内容": "Preview what will be sent", "发送给 AI 提取": "Send to AI", "按规则提取": "Extract with rules",
  "发送的部分": "Sent part", "原字数": "Characters", "发送字数": "Sent", "查看要发送的文字": "Show the text to be sent",
  "逐项对照原文修改（每项旁边标了出处）。表格统一为“行 = 偏移量、列 = 控制图”；列名要和下面控制图的名称一致才能对照。":
    "Check each item against the paper (sources are shown). Tables use rows = shifts and columns = charts; column names must match the chart names to be compared.",
  "论文信息": "Paper", "题目": "Title", "作者": "Authors", "年份": "Year", "期刊/会议": "Venue", "arXiv 编号": "arXiv id",
  "数据结构": "Data structure", "维数 p": "Dimension p", "子组大小 n": "Subgroup size n", "分布": "Distribution", "自由度": "Degrees of freedom",
  "自相关": "Autocorrelation", "未说明": "Not stated", "单变量": "Univariate", "多元": "Multivariate", "正态": "Normal", "t 分布": "t", "伽马": "Gamma",
  "对数正态": "Lognormal", "其他": "Other", "无": "None", "创新点与方法概述": "Contributions and method summary", "创新点（每行一条）": "Contributions (one per line)",
  "方法概述": "Method summary", "统计量": "Statistic", "名称": "Name", "对应的图": "Matching chart", "公式（LaTeX）": "Formula (LaTeX)",
  "递推说明（能用 numpy 实现的描述；自定义统计量时交给 AI 起草）": "Recursion (numpy-implementable; used for AI drafting of custom statistics)",
  "控制限": "Control limit", "怎么定": "How chosen", "固定常数（h 或 L）": "Constant (h or L)", "按目标 ARL₀ 模拟校准": "Calibrated to a target ARL₀",
  "渐近分布": "Asymptotic", "目标 ARL₀": "Target ARL₀", "控制限数值": "Limit value", "模拟设置": "Simulation settings", "偏移类型": "Shift type",
  "均值阶跃偏移": "Step mean shift", "标准差 ×(1+δ)": "SD × (1+δ)", "方差 ×(1+δ)": "Variance × (1+δ)", "线性漂移": "Linear drift", "偏移单位": "Shift unit",
  "单个观测的 σ": "σ of one observation", "子组均值的标准误": "Standard error of the subgroup mean", "马氏距离": "Mahalanobis distance",
  "重复次数": "Replications", "ARL 类型": "ARL type", "零态": "Zero-state", "稳态": "Steady-state", "稳态 τ": "Steady-state τ", "在控参数": "In-control parameters",
  "已知": "Known", "Phase I 估计": "Estimated (Phase I)", "偏移量（逗号分隔；表格里的偏移会自动并入）": "Shift sizes (comma-separated; table shifts are added automatically)",
  "在控过程描述": "In-control process", "参与比较的控制图（表格的列名要能对上这里的名称）": "Charts compared (table columns must match these names)",
  "列名 / 名称": "Column / name", "图的类型": "Chart type", "本文方法": "Proposed", "出处": "Source", "时变": "Time-varying",
  "+ 添加控制图": "+ Add chart", "论文报告的表格（行 = 偏移量，列 = 控制图）": "Reported tables (rows = shifts, columns = charts)", "+ 添加表格": "+ Add table",
  "表格编号": "Table id", "表题": "Caption", "指标": "Measure", "+ 行": "+ Row", "− 末行": "− Last row", "+ 列": "+ Column", "− 末列": "− Last column",
  "转置": "Transpose", "删除这张表": "Delete table", "实证数据与备注": "Empirical data and notes", "实证数据及处理方式": "Empirical data and handling",
  "复现时要注意的细节（每行一条）": "Reproduction notes (one per line)", "保存修改并生成复现方案": "Save and build the plan",
  "EWMA、Shewhart 填 L（σ 的倍数，例如 2.814、3）；CUSUM、MEWMA、MCUSUM、T² 填 h（统计量尺度）。留空时按目标 ARL₀ 校准。":
    "Use L (multiples of σ, e.g. 2.814, 3) for EWMA and Shewhart; h (statistic scale) for CUSUM, MEWMA, MCUSUM, T². Leave blank to calibrate to the target ARL₀.",
  "精度": "Precision", "快速（每个偏移 500 次）": "Fast (500 runs per shift)", "标准（2000 次）": "Standard (2000)", "精细（10000 次）": "Fine (10000)",
  "按论文的重复次数": "Paper's replications", "随机种子": "Random seed", "对照容差（%）": "Comparison tolerance (%)", "偏移单位（子组时）": "Shift unit (subgroups)",
  "按提取结果": "From extraction", "单个观测的 σ（乘 √n）": "σ of one observation (× √n)", "子组均值的标准误（不换算）": "SE of the subgroup mean (no scaling)",
  "生成复现方案": "Build plan", "运行复现": "Run reproduction", "提取结果改过了：请重新生成方案。": "The extraction changed: rebuild the plan.",
  "项目": "Item", "设置": "Setting", "每张图的复现方式": "How each chart is reproduced", "论文里的图": "Chart in paper", "映射": "Mapping",
  "控制限方式": "Limit", "计算": "Computation", "说明": "Notes", "用论文的控制限": "Paper's limit", "按目标 ARL₀ 校准": "Calibrate to ARL₀",
  "马尔可夫链": "Markov chain", "蒙特卡洛": "Monte Carlo", "表格的列对应哪张图": "Which chart each table column maps to", "（不对照）": "(not compared)",
  "控制台补的假设（论文没写清的地方）": "Assumptions the console filled in", "没有需要补的假设。": "No assumptions needed.",
  "已保存的自定义统计量编号": "Saved custom statistic id", "用这个编号": "Use this id", "让 AI 起草统计量": "Ask AI to draft the statistic",
  "保存到控制图库并使用": "Save to the chart library and use it",
  "控制台没有对应的内置图。可以让 AI 按下面的描述起草（用你自己的密钥，只有点了才调用），或在“方法设计”页自己写公式/代码，保存后把编号（custom_ 开头）填在这里。":
    "No built-in chart matches. Ask AI to draft it from the description below (your key, only when you click), or write a formula/code on the Method design page and enter its id (custom_…) here.",
  "论文": "Paper", "复现 ± SE": "Reproduced ± SE", "相对差": "Rel. diff.", "未运行": "Not run",
  "红色格子：|复现 − 论文| 超过 max(2·SE, 容差%, 论文数值的舍入误差)；把鼠标停在格子上可看可能原因。马尔可夫链的格子没有 ± SE。":
    "Red cells: |reproduced − paper| exceeds max(2·SE, tolerance %, rounding of the paper's value); hover for likely causes. Markov-chain cells have no ± SE.",
  "论文与复现的 ARL 曲线": "Paper vs reproduced ARL curves", "差异的可能原因": "Likely causes of differences", "控制台补的假设（改后重跑）": "Assumptions (edit and rerun)",
  "按新容差重新对照": "Recompare with new tolerance", "导出 CSV 和 JSON 复现记录": "Export CSV and JSON record", "生成知识卡片": "Draft a knowledge card",
  "覆盖已有卡片": "Overwrite existing card", "保存到知识库": "Save to knowledge base", "δ \\ 图": "δ \\ chart",
  "虚线□ 论文；实线● 复现": "dashed □ paper; solid ● reproduced", "ARL（对数）": "ARL (log)", "自定义统计量": "Custom statistic",
};
if (typeof window !== "undefined") window.REPRO_I18N = REPRO_I18N;
try { if (typeof I18N_DICT !== "undefined") Object.assign(I18N_DICT, REPRO_I18N); } catch (e) { /* 没有 i18n.js 时忽略 */ }

(function reproAuto() {
  if (typeof document === "undefined") return;
  const auto = () => { if (!REPRO_INITED && document.getElementById("reproBox")) reproInit(); };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", auto); else auto();
  document.addEventListener("pageshown", e => { if (e.detail && e.detail.name === "repro") auto(); });
})();

if (typeof module !== "undefined") module.exports = { REPRO_I18N, reproInit, reproStartWith };
