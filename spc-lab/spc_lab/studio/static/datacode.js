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

// 服务器返回的出错说明是中文；英文界面按下面的写法换成英文（写法没对上的原样显示）
const DC_ERR_EN = [
  [/^第 (\S+) 行：不允许 import (\S+)（可用：(.*)）$/, (m) => `Line ${m[1]}: import ${m[2]} is not allowed (allowed: ${m[3].split("、").join(", ")})`],
  [/^第 (\S+) 行：不允许 import \*$/, (m) => `Line ${m[1]}: import * is not allowed`],
  [/^第 (\S+) 行：不允许 import (\S+)$/, (m) => `Line ${m[1]}: import ${m[2]} is not allowed`],
  [/^第 (\S+) 行：不允许 from (\S+) import$/, (m) => `Line ${m[1]}: from ${m[2]} import is not allowed`],
  [/^第 (\S+) 行：不允许导入 (\S+)$/, (m) => `Line ${m[1]}: importing ${m[2]} is not allowed`],
  [/^第 (\S+) 行：不允许使用 (\S+)$/, (m) => `Line ${m[1]}: ${m[2]} is not allowed`],
  [/^第 (\S+) 行：不允许访问以下划线开头的属性 (\S+)$/, (m) => `Line ${m[1]}: attributes starting with an underscore (${m[2]}) are not allowed`],
  [/^第 (\S+) 行：不允许 global \/ nonlocal$/, (m) => `Line ${m[1]}: global / nonlocal is not allowed`],
  [/^第 (\S+) 行：不允许异步写法$/, (m) => `Line ${m[1]}: async code is not allowed`],
  [/^第 (\S+) 行：类不能继承、不能带装饰器$/, (m) => `Line ${m[1]}: classes cannot inherit or use decorators`],
  [/^第 (\S+) 行：字符串里不能有两个连着的下划线（__）$/, (m) => `Line ${m[1]}: strings cannot contain a double underscore (__)`],
  [/^语法错误：第 (\S+) 行 (.*)$/, (m) => `Syntax error on line ${m[1]}: ${m[2]}`],
  [/^代码是空的$/, () => "The code is empty"],
  [/^请填写代码$/, () => "Enter some code"],
  [/^代码太长（上限 (\d+) 个字符）$/, (m) => `The code is too long (limit ${m[1]} characters)`],
  [/^代码里有不可见的控制字符$/, () => "The code contains invisible control characters"],
  [/^代码运行超过 (\d+) 秒，已经中止。.*$/, (m) => `The code ran for more than ${m[1]} s and was stopped. Use fewer loops and numpy's vector operations instead.`],
  [/^代码占用的内存超过 (.+)，已经中止。.*$/, (m) => `The code used more than ${m[1].replace("GB", " GB").replace("MB", " MB")} of memory and was stopped. Use smaller arrays or process the data in chunks.`],
  [/^代码占用内存太多$/, () => "The code used too much memory"],
  [/^代码交回的结果太大$/, () => "The result returned by the code is too large"],
  [/^代码交回的结果读不出来$/, () => "The result returned by the code could not be read"],
  [/^代码交回的结果格式不对$/, () => "The result returned by the code has the wrong format"],
  [/^结果里有不能交回的值$/, () => "The result contains values that cannot be returned"],
  [/^save_dataset 交回的结果格式不对$/, () => "save_dataset returned data in the wrong format"],
  [/^save_dataset 交回的列格式不对$/, () => "save_dataset returned columns in the wrong format"],
  [/^「(.*)」各列长度不一致$/, (m) => `“${m[1]}”: the columns have different lengths`],
  [/^「(.*)」没有列或没有行$/, (m) => `“${m[1]}” has no columns or no rows`],
  [/^「(.*)」的列「(.*)」不是数字$/, (m) => `“${m[1]}”: column “${m[2]}” is not numeric`],
  [/^结果太大（上限 (\S+) 百万格）$/, (m) => `The result is too large (limit ${m[1]} million cells)`],
  [/^输入数据太大（约 (\S+) 百万格，上限 (\S+) 百万格）.*$/, (m) => `The input data are too large (about ${m[1]} million cells, limit ${m[2]} million); select only the datasets you need`],
  [/^一次最多用 (\d+) 份数据集$/, (m) => `At most ${m[1]} datasets per run`],
  [/^代码没有运行成功$/, () => "The code did not run successfully"],
  [/^运行代码的环境没有准备好，代码没有运行（(.*)）$/, (m) => `The environment for running code could not be set up, so the code did not run (${m[1]})`],
  [/^这台电脑上没能启动单独的进程来运行代码。.*$/, () => "A separate process to run the code could not be started on this computer. For safety the console never runs code in its own process."],
  [/^第 (\d+) 行：(.*)$/, (m) => `Line ${m[1]}: ${m[2]}`],
];
function dcErr(s) {
  s = String(s == null ? "" : s);
  if (typeof LANG === "undefined" || LANG !== "en") return s;
  for (const [re, f] of DC_ERR_EN) { const m = s.match(re); if (m) return f(m); }
  return s;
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
    const ul = el("ul", { class: "dc-err" }); (r.errors || []).forEach(w => ul.append(el("li", {}, dcErr(w)))); box.append(ul);
    if (r.detail) {
      const det = el("details", { class: "dc-detail" });
      det.append(el("summary", {}, zhEn("技术细节（查原因用）", "Technical details (for troubleshooting)")), el("pre", {}, String(r.detail).replace(/^退出码 /, zhEn("退出码 ", "Exit code "))));
      box.append(det);
    }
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
    DC.last = r; dcRenderResult(r);
    dcLoadRuns();
    if (r.ok && r.datasets_made.length && typeof preview === "function") preview(r.datasets_made[0].id);
  } catch (e) { try { e.message = dcErr(e.message); } catch (e2) { /* 只读时原样 */ } fail(btn, msg, e); }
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
    if (!x.ok && x.errors && x.errors.length) d.append(el("p", { class: "msg err" }, x.errors.map(dcErr).join(zhEn("；", "; "))));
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

function dcShowLimits() {
  const r = DC.settings, lim = $("dcLimits"); if (!r || !lim) return;
  lim.textContent = zhEn(`每次最多 ${r.limits.seconds} 秒、${r.limits.mem_mb} MB 内存，最多存 ${r.limits.outputs} 份新数据集。能 import：${r.modules.join("、")}。`,
    `At most ${r.limits.seconds} s and ${r.limits.mem_mb} MB per run, up to ${r.limits.outputs} new datasets. Allowed imports: ${r.modules.join(", ")}.`);
}

async function dcSettings(change) {
  try {
    const r = await post("/api/data/code_settings", change || {});
    DC.settings = r;
    const cb = $("dcAllowAi"); if (cb) cb.checked = !!r.allow_ai;
    dcShowLimits();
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
if (typeof document !== "undefined" && document.addEventListener) document.addEventListener("langchange", () => {
  if (!DC.inited) return;
  dcOrderHint(); dcShowLimits();
  if (DC.last && $("dcResult") && $("dcResult").childNodes.length) dcRenderResult(DC.last);
  if ($("dcBox") && $("dcBox").open) dcLoadRuns();
});
if (typeof window !== "undefined") Object.assign(window, { dcRun, dcLoadRuns, dcRenderResult });
