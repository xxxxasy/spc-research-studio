"use strict";
// 数据中心：用代码处理数据（/api/data/code_run）。选几份输入数据集、写几行 Python（numpy）代码，结果存成新数据集；
// 原来的数据集不变。代码在受限的子进程里运行：不能联网、不能读写文件，有时间和内存上限（见 sandbox/datacode.py）。
// 下面的“运行记录”列出网页上和 AI 助手运行过的每一段代码：谁运行的、输入、打印的文字、生成的数据集；
// 可以放回代码框重新运行，或下载成独立的 .py 文件在别处复现。另有“允许 AI 写代码处理数据”的开关。
const DC = { settings: null };

function dcInputs() { return [...document.querySelectorAll("#dcInputs input[type=checkbox]:checked")].map(x => x.value); }

function dcFillInputs(list) {
  const box = $("dcInputs"); if (!box) return;
  const keep = new Set(dcInputs());
  box.innerHTML = "";
  if (!list.length) { box.append(el("p", { class: "small" }, zhEn("还没有数据集：先导入或生成一份。", "No datasets yet: import or generate one first."))); return; }
  list.forEach(d => {
    const lab = el("label", { class: "check dc-in" });
    const cb = el("input", { type: "checkbox", value: d.id });
    cb.checked = keep.has(d.id);
    cb.onchange = dcOrderHint;
    lab.append(cb, ` ${d.name}（${d.id}，${d.rows} × ${d.cols}）`);
    box.append(lab);
  });
  dcOrderHint();
}

function dcOrderHint() {
  const ids = dcInputs(), h = $("dcOrder"); if (!h) return;
  h.textContent = ids.length
    ? zhEn("代码里：", "In the code: ") + ids.map((id, i) => {
      const d = DATASETS.find(x => x.id === id); return `data[${i}] = ${d ? d.name : id}`;
    }).join("；")
    : zhEn("没选输入数据集时代码里 data 是空的（可以只生成数据）。", "With no input selected, data is empty (the code can still create data).");
}

function dcCols(cols) { return Array.isArray(cols) ? cols.join(zhEn("、", ", ")) : ""; }

function dcRenderResult(r) {
  const box = $("dcResult"); box.innerHTML = "";
  const iso = r.isolation || {};
  if (r.datasets_made && r.datasets_made.length) {
    box.append(el("h4", {}, zhEn("生成的数据集", "Datasets created")));
    const ul = el("ul");
    r.datasets_made.forEach(d => {
      const li = el("li");
      const a = el("a", { href: "#", "data-ds": d.id }, `${d.name}（${d.id}）`);
      a.onclick = ev => { ev.preventDefault(); if (typeof preview === "function") preview(d.id); };
      li.append(a, zhEn(`：${d.rows} 行 × ${d.cols} 列（${dcCols(d.columns)}）`, `: ${d.rows} rows × ${d.cols} columns (${dcCols(d.columns)})`));
      ul.append(li);
    });
    box.append(ul);
  }
  if (r.printed) {
    box.append(el("h4", {}, zhEn("打印的文字", "Printed output")));
    box.append(el("pre", { class: "dc-out" }, r.printed));
  }
  if (r.result != null) {
    box.append(el("h4", {}, "result"));
    box.append(el("pre", { class: "dc-out" }, JSON.stringify(r.result, null, 1)));
  }
  if (r.warnings && r.warnings.length) {
    box.append(el("h4", {}, zhEn("提醒", "Warnings")));
    const ul = el("ul"); r.warnings.forEach(w => ul.append(el("li", {}, w))); box.append(ul);
  }
  if (!r.ok) {
    box.append(el("h4", {}, zhEn("出错的原因", "What went wrong")));
    const ul = el("ul", { class: "dc-err" }); (r.errors || []).forEach(w => ul.append(el("li", {}, w))); box.append(ul);
    if (r.traceback) box.append(el("pre", { class: "dc-out" }, r.traceback));
  }
  if (r.seconds != null) {
    box.append(el("p", { class: "small" }, zhEn(`用时 ${r.seconds} 秒。`, `Took ${r.seconds} s. `) +
      (iso.process ? zhEn("在单独的受限进程里运行", "Ran in a separate restricted process") +
        (iso.os_sandbox ? zhEn("（另加系统沙箱：不能联网、不能写别处的文件）", " (plus the system sandbox: no network, no writes elsewhere)") : "") + zhEn("。", ".") : "")));
  }
}

async function dcRun() {
  const btn = $("dcRun"), msg = $("dcMsg");
  const code = $("dcCode").value;
  if (!code.trim()) { fail(btn, msg, new Error(zhEn("请填写代码", "Please enter code"))); return; }
  busy(btn, msg, zhEn("正在运行代码……", "Running the code…"));
  try {
    const r = await post("/api/data/code_run", { code, datasets: dcInputs(), new_name: $("dcName").value, by: "user" });
    setDatasets(r.datasets);
    btn.disabled = false;
    msg.className = r.ok ? "msg" : "msg err";
    msg.textContent = r.ok
      ? (r.datasets_made.length ? zhEn(`运行完了，生成 ${r.datasets_made.length} 份新数据集。`, `Done: ${r.datasets_made.length} new dataset(s).`)
        : zhEn("运行完了（没有用 save_dataset 存新数据集）。", "Done (no dataset saved with save_dataset)."))
      : zhEn("代码没有运行成功，没有生成数据集。", "The code did not run successfully; no dataset was created.");
    dcRenderResult(r);
    dcLoadRuns();
    if (r.ok && r.datasets_made.length && typeof preview === "function") preview(r.datasets_made[0].id);
  } catch (e) { fail(btn, msg, e); }
}

function dcWhen(t) {
  try { return new Date(t * 1000).toLocaleString(UI_EN() ? "en-GB" : "zh-CN", { hour12: false }); } catch (e) { return ""; }
}

async function dcExport(id) {
  try {
    const r = await post("/api/data/code_export", { run: id });
    await saveFile(new Blob([r.text], { type: "text/x-python" }), r.filename);
  } catch (e) { fail(null, $("dcMsg"), e); }
}

async function dcLoadRuns() {
  const box = $("dcRuns"); if (!box) return;
  let r;
  try { r = await post("/api/data/code_runs", {}); } catch (e) { return; }
  box.innerHTML = "";
  if (!r.runs.length) { box.append(el("p", { class: "small" }, zhEn("还没有运行过。", "Nothing has been run yet."))); return; }
  r.runs.slice(0, 20).forEach(x => {
    const d = el("details", { class: "dc-run", "data-run": x.id });
    const who = x.by === "ai" ? zhEn("AI 助手", "AI assistant") : zhEn("你", "You");
    const outs = (x.outputs || []).map(o => `${o.name}（${o.id}）`).join(zhEn("、", ", "));
    const sum = el("summary");
    sum.append(el("span", { class: x.ok ? "ok" : "bad" }, x.ok ? "✓" : "✗"),
      ` ${dcWhen(x.time)} · ${who} · ` + zhEn("输入：", "Inputs: ") + ((x.inputs || []).map(i => i.name).join(zhEn("、", ", ")) || zhEn("无", "none")) +
      (outs ? zhEn(" → 生成：", " → created: ") + outs : ""));
    d.append(sum, el("pre", { class: "dc-code" }, x.code));
    if (x.printed) d.append(el("pre", { class: "dc-out" }, x.printed));
    if (!x.ok && x.errors && x.errors.length) d.append(el("p", { class: "msg err" }, x.errors.join(zhEn("；", "; "))));
    const act = el("div", { class: "actions" });
    const put = el("button", { type: "button", class: "btn-small" }, zhEn("放回代码框", "Put back in the editor"));
    put.onclick = () => {
      $("dcCode").value = x.code;
      const ids = new Set((x.inputs || []).map(i => i.id));
      document.querySelectorAll("#dcInputs input[type=checkbox]").forEach(cb => { cb.checked = ids.has(cb.value); });
      dcOrderHint();
      $("dcCode").focus();
    };
    const dl = el("button", { type: "button", class: "btn-small" }, zhEn("下载成 .py 文件", "Download as .py"));
    dl.onclick = () => dcExport(x.id);
    act.append(put, dl); d.append(act);
    box.append(d);
  });
}

async function dcSettings(change) {
  try {
    const r = await post("/api/data/code_settings", change || {});
    DC.settings = r;
    const cb = $("dcAllowAi"); if (cb) cb.checked = !!r.allow_ai;
    const lim = $("dcLimits");
    if (lim) lim.textContent = zhEn(`每次最多 ${r.limits.seconds} 秒、${r.limits.mem_mb} MB 内存，最多存 ${r.limits.outputs} 份新数据集。能 import：${r.modules.join("、")}。`,
      `At most ${r.limits.seconds} s and ${r.limits.mem_mb} MB per run, up to ${r.limits.outputs} new datasets. Allowed imports: ${r.modules.join(", ")}.`);
    if (change) {
      const m = $("dcMsg"); m.className = "msg";
      m.textContent = r.allow_ai ? zhEn("AI 助手可以写代码处理数据了。", "The AI assistant may now write code to process data.")
        : zhEn("已关掉：AI 助手不会再运行代码。", "Turned off: the AI assistant will not run code.");
    }
  } catch (e) { /* 在线演示等没有这个接口时不显示 */ }
}

function dcInit() {
  if (!$("dcPanel") || DC.inited) return;
  DC.inited = true;
  $("dcRun").onclick = dcRun;
  $("dcExample").onclick = () => { if (DC.settings) $("dcCode").value = DC.settings.example; };
  $("dcAllowAi").onchange = () => dcSettings({ allow_ai: $("dcAllowAi").checked });
  $("dcBox").addEventListener("toggle", () => { if ($("dcBox").open) { dcSettings(); dcLoadRuns(); } });
  onDatasets(dcFillInputs);
  dcFillInputs(DATASETS || []);
  dcSettings();
}
if (typeof document !== "undefined") {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", dcInit); else dcInit();
}
if (typeof window !== "undefined") Object.assign(window, { dcRun, dcLoadRuns, dcRenderResult });
