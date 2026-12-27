"use strict";
// 使用指南页：左边选一件想做的事，右边看那几步，按钮直接打开对应的页面；左边最下面的“完整手册”是整本手册。
// 手册：显示 docs/使用手册.md（服务器 /api/guide/manual 提供原文），左边目录，右边正文。
// Markdown 只支持手册里用到的写法：标题、段落、列表（可嵌套）、粗体、斜体、行内代码、代码块、表格、引用、分隔线、链接。
// 全部用 DOM 节点拼出来（不把原文当 HTML 插入）。网址链接在新窗口打开，手册内的 #锚点 跳到对应标题。

const GUIDE = { loaded: false, loading: null, text: "", heads: [], ui: null, task: "import" };

function guideSlug(text, used) {
  let s = String(text).trim().toLowerCase().replace(/[\s]+/g, "-").replace(/[^\w一-鿿-]/g, "");
  if (!s) s = "section";
  let out = s, k = 2;
  while (used.has(out)) out = `${s}-${k++}`;
  used.add(out);
  return out;
}

// 行内：`代码`、**粗体**、*斜体*、[文字](链接)、<网址>、$公式$（mathtext.js 排成真正的上下标）
function guideInline(parent, text) {
  const re = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\[[^\]]+\]\([^)\s]+\))|(<https?:\/\/[^>\s]+>)|(\*[^*\s][^*]*\*)|(\$[^$\s][^$\n]*?\$)/g;
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) parent.append(document.createTextNode(text.slice(last, m.index)));
    const t = m[0];
    if (m[1]) parent.append(el("code", {}, t.slice(1, -1)));
    else if (m[2]) { const b = el("strong"); guideInline(b, t.slice(2, -2)); parent.append(b); }
    else if (m[3]) {
      const mm = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(t);
      parent.append(guideLink(mm[1], mm[2]));
    } else if (m[4]) parent.append(guideLink(t.slice(1, -1), t.slice(1, -1)));
    else if (m[5]) { const i = el("em"); guideInline(i, t.slice(1, -1)); parent.append(i); }
    else if (m[6]) {
      const s = el("span");
      if (typeof MathText !== "undefined") s.innerHTML = MathText.html(t); else s.textContent = t.slice(1, -1);
      parent.append(s);
    }
    last = m.index + t.length;
  }
  if (last < text.length) parent.append(document.createTextNode(text.slice(last)));
}
function guideLink(label, href) {
  if (/^https?:\/\//i.test(href)) {
    const a = el("a", { href, target: "_blank", rel: "noopener noreferrer" });
    guideInline(a, label);
    return a;
  }
  if (href.startsWith("#")) {
    const a = el("a", { href: "#guide", "data-anchor": href.slice(1) });
    guideInline(a, label);
    a.addEventListener("click", (e) => { e.preventDefault(); guideJump(href.slice(1)); });
    return a;
  }
  const s = el("span", { class: "guide-ref", title: href });   // 指向仓库里其他文件的链接：只显示文字
  guideInline(s, label);
  return s;
}

function guideTableRow(line) {
  let t = line.trim();
  if (t.startsWith("|")) t = t.slice(1);
  if (t.endsWith("|")) t = t.slice(0, -1);
  return t.split(/(?<!\\)\|/).map(c => c.trim().replace(/\\\|/g, "|"));
}

// 原文 → DOM；返回 {body, heads:[{level, text, id}]}
function guideRender(md) {
  const body = el("div", { class: "guide-body" });
  const heads = [], used = new Set();
  const lines = String(md || "").replace(/\r\n?/g, "\n").split("\n");
  let i = 0;
  const isBlank = (l) => !l || !l.trim();
  const listRe = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
  while (i < lines.length) {
    const line = lines[i];
    if (isBlank(line)) { i++; continue; }
    // 代码块
    if (/^\s*```/.test(line)) {
      const buf = []; i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) buf.push(lines[i++]);
      i++;
      body.append(el("pre", { class: "guide-code" }, buf.join("\n")));
      continue;
    }
    // 标题
    const h = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line);
    if (h) {
      const level = h[1].length, text = h[2];
      const id = "g-" + guideSlug(text, used);
      const node = el("h" + Math.min(6, level + 1), { id, class: "guide-h guide-h" + level });
      guideInline(node, text);
      body.append(node);
      heads.push({ level, text: node.textContent, id });
      i++; continue;
    }
    // 分隔线
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { body.append(el("hr")); i++; continue; }
    // 表格
    if (/^\s*\|/.test(line) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const head = guideTableRow(line); i += 2;
      const rows = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(guideTableRow(lines[i++]));
      const wrap = el("div", { class: "scroll guide-table" });
      const table = el("table"), thead = el("thead"), tr0 = el("tr");
      head.forEach(c => { const th = el("th"); guideInline(th, c); tr0.append(th); });
      thead.append(tr0); table.append(thead);
      const tb = el("tbody");
      rows.forEach(r => { const tr1 = el("tr"); head.forEach((_, k) => { const td = el("td"); guideInline(td, r[k] || ""); tr1.append(td); }); tb.append(tr1); });
      table.append(tb); wrap.append(table); body.append(wrap);
      continue;
    }
    // 引用
    if (/^\s*>/.test(line)) {
      const buf = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
      const q = el("blockquote", { class: "guide-quote" });
      q.append(guideRender(buf.join("\n")).body);
      body.append(q);
      continue;
    }
    // 列表（按缩进嵌套）
    if (listRe.test(line)) {
      const stack = [];   // [{indent, list, lastLi}]，外层在前
      let top = null;
      while (i < lines.length) {
        const l = lines[i];
        const m = listRe.exec(l);
        if (m) {
          const indent = m[1].replace(/\t/g, "    ").length, ordered = /\d/.test(m[2]);
          if (stack.length && indent <= stack[0].indent && ordered !== stack[0].ordered) break;   // 换了一种列表：另起一个
          while (stack.length > 1 && stack[stack.length - 1].indent > indent) stack.pop();
          let cur = stack[stack.length - 1];
          if (!cur || (indent > cur.indent && cur.lastLi)) {
            const list = el(ordered ? "ol" : "ul", { class: "guide-list" });
            if (ordered) { const n = parseInt(m[2], 10); if (n > 1) list.setAttribute("start", String(n)); }
            if (cur) cur.lastLi.append(list); else top = list;
            cur = { indent, ordered, list, lastLi: null };
            stack.push(cur);
          }
          const li = el("li");
          guideInline(li, m[3]);
          cur.list.append(li); cur.lastLi = li;
          i++;
        } else if (!isBlank(l) && /^\s{2,}\S/.test(l) && stack.length) {   // 列表项的续行
          const li = stack[stack.length - 1].lastLi;
          li.append(document.createTextNode(" ")); guideInline(li, l.trim());
          i++;
        } else if (isBlank(l) && i + 1 < lines.length && listRe.test(lines[i + 1])) {
          i++;
        } else break;
      }
      if (top) body.append(top);
      continue;
    }
    // 段落
    const buf = [];
    while (i < lines.length && !isBlank(lines[i]) && !/^(#{1,6})\s/.test(lines[i]) && !/^\s*```/.test(lines[i])
           && !listRe.test(lines[i]) && !/^\s*>/.test(lines[i]) && !(/^\s*\|/.test(lines[i]) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1]))) {
      buf.push(lines[i++].trim());
    }
    if (!buf.length) { i++; continue; }
    const p = el("p");
    guideInline(p, buf.join(" "));
    body.append(p);
  }
  return { body, heads };
}

function guideJump(id) {
  let t = document.getElementById(id);
  if (!t) {   // 手册里写的锚点是原标题：按标题文字找
    const want = decodeURIComponent(id).replace(/^g-/, "");
    t = [...document.querySelectorAll("#guideBox .guide-h")].find(h => h.id === "g-" + want || h.textContent.trim().toLowerCase().replace(/\s+/g, "-") === want.toLowerCase());
  }
  if (t) t.scrollIntoView({ behavior: "smooth", block: "start" });
}

// ---------------------------------------------------------------- “选一件想做的事”：任务表
// tut = 直接用教程（help.js 的 TUTORIALS）里同名那一份的步骤和示例；没有合适教程的，在这里写短步骤。
// page / load = 主按钮打开哪一页、先载入哪份示例（交给 help.js 的 helpOpen）；act: "lock" = 打开左下角的密码锁。
// man = 手册里对应的标题（英文手册只有快速入门，对到大标题）；kw = 只用来搜索的词。
// 步骤里加引号的按钮名、选项名都要和界面上的一致（tests/test_guide_tasks.py 逐个核对）。
const GUIDE_GROUPS = [["data", "数据中心", "Data Center"], ["method", "方法设计", "Method Design"], ["sim", "仿真实验", "Simulation Experiments"],
  ["empirical", "案例应用", "Case Studies"], ["export", "项目导出", "Project Export"], ["other", "其他", "Other"]];
const GUIDE_TASKS = [
  { id: "import", group: "data", tut: "import", man: ["数据", "Pages"], kw: "excel csv xlsx 上传 upload 打开文件",
    zh: { title: "导入自己的数据", when: "你有一份 CSV 或 Excel 文件，想用它画图、做分析。" },
    en: { title: "Import my own data", when: "You have a CSV or Excel file and want to chart or analyse it." } },
  { id: "samples", group: "data", page: "data", man: ["数据", "First steps"], kw: "示例 练习 example",
    zh: { title: "没有数据，先用示例试试", when: "手边没有数据，或者只想先看看软件能做什么。", steps: [
      "打开“数据”页，点“载入示例数据”。列表里会多出几份示例。",
      "每份示例都写了用途。挑一份，在“用它分析…”里选要去的页面。",
      "示例不会和你自己的数据混在一起。不需要时，点“移除全部示例”。" ] },
    en: { title: "Try it with sample data", when: "You have no data at hand, or just want to see what the app can do.", steps: [
      "Open the Data page and click “Load sample data”. Several samples appear in the list.",
      "Each sample says what it is for. Pick one and choose a page under “Analyse with…”.",
      "Samples are kept apart from your own data, and you can remove them at any time." ] } },
  { id: "health", group: "data", page: "data", load: ["轴径"], man: ["数据体检与实证建议", "Pages"], kw: "缺失 离群 正态 自相关 missing outlier",
    zh: { title: "检查数据能不能用", when: "画图之前，想知道数据有没有缺失、异常值，够不够长。", steps: [
      "在“数据”页找到“数据体检与实证建议”。",
      "选数据集，勾选要检查的列，也可以点“全选”。",
      "点“一键体检”。",
      "看“体检结果”：每一项都写明有没有问题，以及怎么处理。",
      "下面的“实证分析建议”会告诉你接着用哪种控制图。" ] },
    en: { title: "Check whether my data are usable", when: "Before charting, you want to know about missing values, outliers and sample size.", steps: [
      "On the Data page, find “Data check and case-study advice”.",
      "Choose the dataset and tick the columns to check, or click “Select all”.",
      "Click “Check the data”.",
      "Read “Check results”: each item says whether there is a problem and what to do.",
      "“Recommendations for empirical analysis” below suggests which chart to use next." ] } },
  { id: "causal", group: "data", page: "causal", man: ["因果数据集", "Pages"], kw: "仿真 模拟 故障 根因 simulate root cause",
    zh: { title: "生成带故障的模拟数据", when: "想要一份知道哪里出了故障的数据，用来检验方法准不准。", steps: [
      "在“模板”里选一种变量关系，也可以自己改下面的方程。",
      "在“2. 故障注入”里选“根因变量”和“故障类型”，填故障有多大、从第几个点开始。",
      "点“解析并画图”，看故障会传到哪些变量。",
      "点“生成数据集”。新数据会出现在“数据”页，并标好哪些行有故障。",
      "只想要一列简单的数据时，用“数据”页的“生成模拟数据”更快。" ] },
    en: { title: "Simulate data with a fault", when: "You want data where you know what went wrong, to test how well a method works.", steps: [
      "Choose how the variables are related under “Template”, or edit the equations below it.",
      "Under “2. Fault injection”, choose the “Root-cause variable” and “Fault type”, then enter how large the fault is and where it starts.",
      "Click “Parse and draw” to see which variables the fault reaches.",
      "Click “Generate dataset”. The new data appear on the Data page, with the faulty rows marked.",
      "For a single simple column, “Simulate data” on the Data page is quicker." ] } },
  { id: "first", group: "method", tut: "start", man: ["质量控制图", "First steps"], kw: "xbar 均值极差 shewhart spc 画图 control chart",
    zh: { title: "画第一张控制图", when: "想看过程稳不稳，有没有异常点。" },
    en: { title: "Draw my first control chart", when: "You want to see whether a process is stable and which points are unusual." } },
  { id: "stat", group: "method", page: "method", man: ["定义统计量", "Pages"], kw: "公式 代码 自定义 新方法 formula code custom",
    zh: { title: "设计自己的统计量", when: "你有一个新的统计量，想和常用的控制图比一比。", steps: [
      "在“定义新统计量”里填“名称”，选好“报警方向”。",
      "“写法”选“公式”，在下面写出统计量。不想自己写，可以先写一句话说明，再点“AI 生成代码”（要先填 AI 密钥）。",
      "点“验证（试运行）”，看它能不能算。",
      "点“保存到控制图库”。它只存在这台电脑上。",
      "到“校准与偏移扫描”页点“＋ 加一个控制图”，选中它，和别的控制图一起比较。" ] },
    en: { title: "Design my own statistic", when: "You have a new statistic and want to compare it with common control charts.", steps: [
      "Under “Define a new statistic”, fill in “Name” and choose the “Signal direction”.",
      "Choose “Formula” and write the statistic. Or describe it in one sentence and click “Generate code with AI” (this needs an AI key).",
      "Click “Validate (trial run)” to see whether it computes.",
      "Click “Save to chart library”. It stays on this computer.",
      "On the Calibration & shift sweep page, click “+ Add a chart” and select it to compare it with other charts." ] } },
  { id: "compare", group: "sim", page: "sweep", man: ["校准与偏移扫描", "Pages"], kw: "ARL ewma cusum 灵敏 检出 蒙特卡洛 monte carlo",
    zh: { title: "比较几种控制图谁发现得更快", when: "要在几种控制图里选一种，或者要做论文里的 ARL 对比表。", steps: [
      "展开“过程、故障与控制图”，留下要比较的控制图。点“＋ 加一个控制图”可以再加。",
      "“目标 ARL₀”先用默认值。它让每张图平时的误报一样少，这样比才公平。",
      "点“一键校准并扫描”，等它算完。",
      "看“ARL 曲线”：偏移相同时，谁的 ARL 小，谁发现得快。",
      "点“下载 CSV”或“下载 LaTeX 表”，把结果存下来。" ] },
    en: { title: "Compare which chart detects faster", when: "You need to choose between charts, or want an ARL comparison table for a paper.", steps: [
      "Open “Process, fault and charts” and keep the charts you want to compare. Click “+ Add a chart” to add more.",
      "Leave “Target ARL₀” at its default. It gives every chart the same false-alarm rate, so the comparison is fair.",
      "Click “Calibrate and sweep” and wait for it to finish.",
      "Read the ARL curves: at the same shift, the chart with the smaller ARL detects faster.",
      "Click “Download CSV” or “Download LaTeX table” to keep the results." ] } },
  { id: "case", group: "empirical", page: "cases", man: ["真实数据集", "Pages"], kw: "实证 案例 nist nab 公开数据 real data case study",
    zh: { title: "用真实数据做案例分析", when: "想在真实的测量数据上走完一遍分析，写进论文或报告。", steps: [
      "在“真实数据集”页挑一份数据。你自己导入的也列在这里。",
      "点这份数据下面的“用这个数据做案例分析”。",
      "软件会自动选列、选控制图，画出图并写出结论。",
      "点结果上方的“＋ 加入报告”，把图和结论收起来。" ] },
    en: { title: "Run a case study on real data", when: "You want to go through a full analysis of real measurements for a paper or report.", steps: [
      "Pick a dataset on the Real datasets page. Files you imported are listed there too.",
      "Click “Run a case study with these data” under it.",
      "The app chooses the column and the chart, draws it and writes the conclusion.",
      "Click “+ Add to report” above the result to collect the chart and the conclusion." ] } },
  { id: "alarm", group: "empirical", page: "alarm", load: ["历史故障"], man: ["可解释报警", "Pages"], kw: "报警 原因 诊断 根因 定位 贡献 diagnose cause",
    zh: { title: "报警后找是哪个变量", when: "控制图报警了，想知道从什么时候开始变的、是哪个变量引起的。", steps: [
      "选“数据集”。用下面的按钮打开时，示例会自动选好。",
      "在“变量列”里选要检查的变量，示例选 temperature、pressure、flow、purity。",
      "在“参考数据行数”里填开头有多少行是正常的，示例填 300。",
      "有故障记录的话，选“历史故障记录列”，示例选 fault_log。",
      "点“解释报警”。结果会写明从哪一行开始变、是哪个变量、像哪类旧故障。" ] },
    en: { title: "Find which variable caused an alarm", when: "A chart signalled, and you want to know when the change began and which variable caused it.", steps: [
      "Choose the dataset. The button below selects the sample for you.",
      "Under “Variable columns”, choose the variables to check; for the sample, temperature, pressure, flow and purity.",
      "Under “Reference rows”, enter how many leading rows are normal; for the sample, 300.",
      "If you have a fault record, choose it as the “Fault log column”; for the sample, fault_log.",
      "Click “Explain alarm”. The result says where the change began, which variable it was and which past fault it resembles." ] } },
  { id: "capability", group: "empirical", tut: "capability", man: ["分析（统计分析）", "Pages"], kw: "cp cpk pp ppk 规格 正态 spec",
    zh: { title: "算过程能力 Cp、Cpk", when: "想知道产品能不能稳定地落在规格范围里。" },
    en: { title: "Compute process capability (Cp, Cpk)", when: "You want to know whether products stay within the specification limits." } },
  { id: "forecast", group: "empirical", page: "forecast", load: ["月度产量"], man: ["预测", "Pages"], kw: "趋势 季节 时间序列 残差 自相关 trend season",
    zh: { title: "数据有趋势或季节时怎么监控", when: "数据本来就会涨跌，直接画控制图会到处报警。", steps: [
      "选“数据集”和“时间序列所在的列”。用下面的按钮打开时，示例已经选好，列选 output。",
      "“模型”选“指数平滑（Holt-Winters）”，“季节周期”填 12（月度数据）。",
      "点“计算”。",
      "看残差的控制图。超出界限的点，就是趋势和季节解释不了的异常。" ] },
    en: { title: "Monitor data with a trend or season", when: "Your data rise and fall by nature, so an ordinary chart would signal everywhere.", steps: [
      "Choose the dataset and the “Column holding the time series”. The button below selects the sample; use column output.",
      "Set “Model” to “Exponential smoothing (Holt-Winters)” and “Season length” to 12 for monthly data.",
      "Click “Compute”.",
      "Look at the control chart of the residuals. Points beyond the limits are changes that trend and season cannot explain." ] } },
  { id: "report", group: "export", page: "report", man: ["报告与项目", "Pages"], kw: "word pdf 打印 汇报 print",
    zh: { title: "导出报告", when: "想把几页的图、表和结论合成一份 Word 或 PDF。", steps: [
      "在各页算出结果后，点结果上方的“＋ 加入报告”。",
      "打开“报告与项目”页，填“报告标题”。",
      "点“按规则写草稿”，软件会写出方法、结果和讨论，你可以直接改。",
      "点“导出 Word”，或者点“打印 / 存为 PDF”。" ] },
    en: { title: "Export a report", when: "You want the charts, tables and conclusions of several pages in one Word or PDF file.", steps: [
      "After computing a result on any page, click “+ Add to report” above it.",
      "Open the Report & project page and fill in “Report title”.",
      "Click “Write draft by rules” to get the methods, results and discussion, which you can edit.",
      "Click “Export Word” or “Print / save as PDF”." ] } },
  { id: "paper", group: "export", page: "paper", man: ["论文初稿", "Pages"], kw: "论文 latex markdown 投稿 manuscript",
    zh: { title: "写论文初稿", when: "实验和案例都做完了，想把结果整理成论文的样子。", steps: [
      "先在各页算出结果，比如 ARL 比较和案例分析。",
      "在“论文初稿”页点“新建论文”。",
      "在“自动填入”里点对应的按钮，设置、表格和图会放进对应的章节。",
      "左边选章节，右边直接改文字。",
      "在“导出”里选 LaTeX、Markdown 或 Word，再点“导出”。" ] },
    en: { title: "Write a paper draft", when: "The experiments and cases are done and you want them arranged as a paper.", steps: [
      "First compute your results, such as the ARL comparison and the case study.",
      "On the Paper draft page, click “New paper”.",
      "Under “Auto-fill”, click the matching button; settings, tables and figures go into their chapters.",
      "Choose a chapter on the left and edit the text on the right.",
      "Under “Export”, choose LaTeX, Markdown or Word, then click “Export”." ] } },
  { id: "project", group: "export", page: "project", man: ["导出项目", "Pages"], kw: "备份 换电脑 压缩包 zip 复现 backup move",
    zh: { title: "把整个项目带走", when: "要换电脑、备份，或者发给合作的人接着做。", steps: [
      "点“保存项目文件”，选一个位置。数据、各页设置、随机种子和报告都在这一个文件里，AI 密钥不会放进去。",
      "在另一台电脑上，点同一页的“打开项目”，选这个文件，就能接着做。",
      "想要一个能直接翻看的压缩包，点“导出全部（zip）”，里面有代码、数据和图。" ] },
    en: { title: "Take the whole project with me", when: "You are changing computers, making a backup or handing the work to someone else.", steps: [
      "Click “Save project file” and choose where to keep it. Data, page settings, random seeds and the report are all in this one file; AI keys are not.",
      "On the other computer, click “Open project” on the same page and choose the file to carry on.",
      "For an archive you can browse, click “Export everything (zip)”; it holds the code, data and figures." ] } },
  { id: "ai", group: "other", tut: "ai", man: ["AI 助手", "Privacy and AI"], kw: "claude openai deepseek 密钥 api key 提问 chat",
    zh: { title: "让 AI 帮忙", when: "不知道该用哪个功能，或者想直接用一句话说出要做的事。" },
    en: { title: "Get help from AI", when: "You are not sure which feature to use, or want to say what you need in plain words." } },
  { id: "lock", group: "other", act: "lock", man: ["本机版：设置密码并加密", "Privacy and AI"], kw: "密码 加密 隐私 安全 登录 password encrypt privacy",
    zh: { title: "设置密码锁", when: "别人也会用这台电脑，你不想让他们看到你的数据。", button: "打开“密码锁”", steps: [
      "点左下角的“密码锁”，会打开“我的偏好”页。",
      "在“新密码”和“再输一次”里输入同一个密码。",
      "点“设置密码并加密”。",
      "屏幕上会出现一次恢复密钥。把它抄下来存好，勾选“我已把恢复密钥保存在安全的地方”，再点“完成”。",
      "以后打开软件要先输入密码。密码和恢复密钥都丢了，数据就找不回来了。" ] },
    en: { title: "Set a password lock", when: "Other people use this computer and you do not want them to see your data.", button: "Open Password lock", steps: [
      "Click “Password lock” at the bottom left. It opens the My preferences page.",
      "Type the same password under “New password” and “Repeat”.",
      "Click “Set password and encrypt”.",
      "A recovery key is shown once. Write it down, tick “I have saved the recovery key somewhere safe”, then click “Done”.",
      "From then on the app asks for the password when it opens. If you lose both the password and the key, the data cannot be recovered." ] } },
];
const GT_TEXT = {
  zh: { lead: "想做什么", search: "搜索", ph: "搜一搜，例如：报警", none: "没有找到。换个词试试，或者打开完整手册。", inManual: "手册里的标题", full: "完整手册",
        back: "返回", more: "手册里的详细说明", sample: "会先载入一份示例数据，不会动你自己的数据。", open: (t) => `打开“${t}”`, change: "换一件事" },
  en: { lead: "What do you want to do?", search: "Search", ph: "Search, e.g. alarm", none: "Nothing found. Try another word or open the full manual.", inManual: "Headings in the manual", full: "Full manual",
        back: "Back", more: "Details in the manual", sample: "A sample dataset is loaded first; your own data are not touched.", open: (t) => `Open ${t}`, change: "Choose another task" },
};
const guideEn = () => typeof LANG !== "undefined" && LANG === "en";

// 一个任务在当前语言下的全部内容；tut 的步骤、示例和页面取自教程
function guideTask(t, en) {
  const own = t[en ? "en" : "zh"];
  const tut = t.tut ? TUTORIALS[en ? "en" : "zh"].find(x => x.id === t.tut) : null;
  return { id: t.id, group: t.group, title: own.title, when: own.when, button: own.button, act: t.act,
    steps: own.steps || (tut ? tut.steps : []), page: t.page || (tut && tut.page), load: t.load || (tut && tut.load) || [], man: t.man[en ? 1 : 0] };
}
// 搜索：任务按标题、说明和关键词找；手册按标题找（空的搜索词 = 全部任务、不列手册标题）
function guideSearch(q, en, heads) {
  const v = String(q || "").trim().toLowerCase();
  const tasks = GUIDE_TASKS.filter(t => { const own = t[en ? "en" : "zh"]; return !v || `${own.title} ${own.when} ${t.kw || ""}`.toLowerCase().includes(v); });
  return { tasks: tasks.map(t => t.id), heads: v ? (heads || []).filter(h => h.level >= 2 && h.level <= 4 && h.text.toLowerCase().includes(v)).slice(0, 8) : [] };
}
function guideFindHead(text) {
  const hs = GUIDE.heads.filter(h => h.level > 1);
  return hs.find(h => h.text === text) || hs.find(h => h.text.startsWith(text)) || null;
}

const GUIDE_NARROW = "(max-width:760px)";
const guideNarrow = () => typeof matchMedia === "function" && matchMedia(GUIDE_NARROW).matches;

// 页面骨架：左边任务列表（窄窗口收成一行，点开再选），右边是选中的任务；手册在另一个框里，两者只显示一个
function guideBuild() {
  const box = $("guideBox"); if (!box) return;
  guideStyle();
  const en = guideEn(), T = GT_TEXT[en ? "en" : "zh"];
  box.innerHTML = "";
  const home = el("div", { id: "guideTasks", class: "gt-wrap" });
  const pick = el("details", { class: "gt-pick", id: "guidePick" });
  pick.open = !guideNarrow();
  const sum = el("summary", {}); sum.append(el("span", {}, T.change));
  const nav = el("nav", { "aria-label": T.lead });
  const q = el("input", { type: "search", id: "guideSearch", placeholder: T.ph, "aria-label": T.search, autocomplete: "off" });
  const list = el("div", { class: "gt-list" });
  const full = el("button", { type: "button", class: "gt-full", id: "guideFull" }, T.full);
  full.onclick = () => guideOpenManual("");
  nav.append(q, list, full);
  pick.append(sum, nav);
  const detail = el("article", { class: "gt-detail", id: "guideDetail" });
  home.append(pick, detail);
  const man = el("div", { id: "guideManualWrap", class: "hidden" });
  const back = el("button", { type: "button", id: "guideBack" }, T.back);
  back.onclick = () => guideView("tasks");
  man.append(back, el("div", { id: "guideManual" }));
  box.append(home, man);
  GUIDE.ui = { home, man, pick, q, list, detail };
  q.addEventListener("input", guideRenderList);
  guideRenderList();
  guideRenderDetail();
}
function guideRenderList() {
  const u = GUIDE.ui, en = guideEn(), T = GT_TEXT[en ? "en" : "zh"];
  const r = guideSearch(u.q.value, en, GUIDE.heads);
  u.list.innerHTML = "";
  GUIDE_GROUPS.forEach(([g, zh, enName]) => {
    const ts = GUIDE_TASKS.filter(t => t.group === g && r.tasks.includes(t.id));
    if (!ts.length) return;
    u.list.append(el("h2", {}, en ? enName : zh));
    ts.forEach(t => {
      const b = el("button", { type: "button", class: "gt-item", "data-task": t.id }, t[en ? "en" : "zh"].title);
      if (t.id === GUIDE.task) b.setAttribute("aria-current", "true");
      b.onclick = () => guidePickTask(t.id);
      u.list.append(b);
    });
  });
  if (r.heads.length) {
    u.list.append(el("h2", {}, T.inManual));
    r.heads.forEach(h => {
      const b = el("button", { type: "button", class: "gt-item gt-head" }, h.text);
      b.onclick = () => guideOpenManual(h.text, h.id);
      u.list.append(b);
    });
  }
  if (!r.tasks.length && !r.heads.length) u.list.append(el("p", { class: "gt-none", role: "status" }, T.none));
}
function guidePickTask(id) {
  GUIDE.task = id;
  Array.from(GUIDE.ui.list.children).forEach(b => {
    if (!b.getAttribute || !b.getAttribute("data-task")) return;
    if (b.getAttribute("data-task") === id) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
  });
  guideRenderDetail();
  if (guideNarrow()) { GUIDE.ui.pick.open = false; if (GUIDE.ui.title && GUIDE.ui.title.focus) GUIDE.ui.title.focus(); }
}
function guideRenderDetail() {
  const en = guideEn(), T = GT_TEXT[en ? "en" : "zh"], box = GUIDE.ui.detail;
  const t = guideTask(GUIDE_TASKS.find(x => x.id === GUIDE.task) || GUIDE_TASKS[0], en);
  box.innerHTML = "";
  const h = el("h2", { class: "gt-title", tabindex: "-1" }, t.title);
  GUIDE.ui.title = h;
  const ol = el("ol", { class: "gt-steps" });
  t.steps.forEach(s => ol.append(el("li", {}, s)));
  const titles = en ? PAGE_TITLES_EN : PAGE_TITLES;
  const go = el("button", { type: "button", class: "primary", id: "guideGo" }, t.button || T.open(titles[t.page] || t.page));
  go.onclick = async () => {
    go.disabled = true;
    try { if (t.act === "lock") guideOpenLock(); else await helpOpen(t); } finally { go.disabled = false; }
  };
  const more = el("button", { type: "button", class: "linkish", id: "guideMore" }, T.more);
  more.onclick = () => guideOpenManual(t.man);
  const acts = el("div", { class: "gt-acts" });
  acts.append(go, more);
  box.append(h, el("p", { class: "gt-when" }, t.when), ol, acts);
  if (t.load.length) box.append(el("p", { class: "gt-note" }, T.sample));
}
// 左下角的“密码锁”（account.js）；服务器版那里是账号菜单，就直接打开“我的偏好”页
function guideOpenLock() {
  const b = document.querySelector("#acctBtn.lockbtn");
  if (b) b.click(); else goPage("profile");
}

function guideView(v) {
  const u = GUIDE.ui; if (!u) return;
  u.home.classList.toggle("hidden", v === "manual");
  u.man.classList.toggle("hidden", v !== "manual");
  if (typeof scrollTo === "function") scrollTo(0, 0);
}
// 打开完整手册；给了标题就跳到那一节
async function guideOpenManual(head, id) {
  guideView("manual");
  await guideLoad();
  const h = id ? { id } : (head ? guideFindHead(head) : null);
  if (h) guideJump(h.id);
}

function guideStyle() {
  if (document.getElementById("guideStyle")) return;
  const st = document.createElement("style"); st.id = "guideStyle";
  st.textContent = `
.gt-wrap { display:grid; grid-template-columns:260px minmax(0, 1fr); gap:0 48px; align-items:start; border-top:1px solid var(--rule); font-family:var(--font-sans); }
.gt-pick { padding:16px 0 0; } .gt-pick > summary { display:none; }
.gt-pick h2 { margin:16px 0 4px; font-size:13px; font-weight:400; color:var(--text-muted); }
.gt-wrap .gt-item, .gt-wrap .gt-full { display:block; width:100%; height:auto; min-height:32px; margin:0; padding:6px 0; border:0; background:none; text-align:left; white-space:normal;
  font-size:14px; font-weight:400; line-height:1.45; color:var(--text); overflow-wrap:anywhere; }
.gt-wrap .gt-item:hover, .gt-wrap .gt-full:hover { background:none; color:var(--text-link); }
.gt-wrap .gt-item[aria-current] { color:var(--danger); font-weight:600; }
.gt-wrap .gt-full { margin-top:16px; padding:12px 0; border-top:1px solid var(--border); color:var(--text-link); }
.gt-none { margin:14px 0 0; font-size:13px; line-height:1.6; color:var(--text-muted); }
.gt-detail { padding:16px 0 32px; max-width:44em; min-width:0; }
.gt-title { margin:0 0 8px; font-family:var(--font-serif); font-size:26px; font-weight:700; line-height:1.3; color:var(--text-strong); text-wrap:balance; } .gt-title:focus-visible { outline:var(--focus-outline); outline-offset:4px; }
.gt-when { margin:0 0 18px; font-size:15px; line-height:1.65; color:var(--text-muted); }
.gt-steps { list-style:none; counter-reset:gt; margin:0 0 22px; padding:0; border-top:1px solid var(--border); }
.gt-steps li { counter-increment:gt; position:relative; padding:11px 0 11px 34px; border-bottom:1px solid var(--border); font-size:15px; line-height:1.65; color:var(--text); overflow-wrap:anywhere; }
.gt-steps li::before { content:counter(gt); position:absolute; left:0; top:11px; color:var(--text-muted); font-variant-numeric:tabular-nums; }
.gt-acts { display:flex; flex-wrap:wrap; align-items:center; gap:8px 16px; } .gt-acts button { height:auto; white-space:normal; text-align:left; }
.gt-note { margin:10px 0 0; font-size:13px; color:var(--text-muted); }
#guideBack { margin:0 0 14px; }
@media (max-width:760px) {
  .gt-wrap { grid-template-columns:minmax(0, 1fr); }
  .gt-pick { padding:0; border-bottom:1px solid var(--border); }
  .gt-pick > summary { display:list-item; margin:0; padding:12px 0; font-size:15px; font-weight:600; color:var(--text-strong); cursor:pointer; }
  .gt-title { font-size:23px; }
}
.guide-wrap { display:grid; grid-template-columns:250px minmax(0, 1fr); gap:32px; align-items:start; }
.guide-toc { position:sticky; top:76px; max-height:calc(100vh - 100px); overflow:auto; }
.guide-toc input { width:100%; margin:8px 0; }
.guide-toc a { display:block; padding:3px 0; color:var(--text); text-decoration:none; font-size:13px; line-height:1.45; }
.guide-toc a:hover { color:var(--text-link); } .guide-toc a.l3 { padding-left:14px; font-size:12.5px; color:var(--text-muted); }
@media (max-width:900px) { .guide-wrap { grid-template-columns:minmax(0, 1fr); gap:0; } .guide-toc { position:static; max-height:40vh; } }
.guide-body { padding:0 0 30px; line-height:1.75; font-size:14px; max-width:52em; overflow-wrap:anywhere; } .guide-body .guide-h { scroll-margin-top:80px; }
.guide-body h2.guide-h1 { font-family:var(--font-serif); font-size:24px; margin:0 0 12px; }
.guide-body h3.guide-h2 { font-size:19px; margin:26px 0 8px; padding-top:10px; border-top:1px solid var(--border); }
.guide-body h4 { font-size:16px; margin:18px 0 6px; } .guide-body code { background:var(--surface-sunken); padding:1px 5px; font-size:.92em; }
.guide-code { background:var(--surface-sunken); padding:10px 12px; overflow:auto; font-size:12.5px; line-height:1.5; }
.guide-table table { border-collapse:collapse; margin:8px 0; } .guide-table th, .guide-table td { padding:5px 9px; text-align:left; vertical-align:top; }
.guide-quote { margin:8px 0; padding:2px 12px; background:var(--surface-sunken); }
.guide-list { margin:4px 0 8px 22px; } .guide-list li { margin:2px 0; } .guide-ref { border-bottom:1px dotted currentColor; }
`;
  document.head.append(st);
}

function guideShowText(text) {
  const box = $("guideManual"); if (!box) return;
  guideStyle();
  box.innerHTML = "";
  const en = typeof LANG !== "undefined" && LANG === "en";
  const { body, heads } = guideRender(text);
  GUIDE.heads = heads;
  const wrap = el("div", { class: "guide-wrap" });
  const toc = el("nav", { class: "panel guide-toc", "aria-label": en ? "Contents" : "目录" });
  toc.append(el("b", {}, en ? "Contents" : "目录"));
  const q = el("input", { type: "search", placeholder: en ? "Filter headings" : "筛选标题", id: "guideFilter", "aria-label": en ? "Filter headings" : "筛选标题" });
  toc.append(q);
  const links = [];
  heads.filter(h => h.level === 2 || h.level === 3).forEach(h => {
    const a = el("a", { href: "#guide", class: "l" + h.level }, h.text);
    a.addEventListener("click", (e) => { e.preventDefault(); guideJump(h.id); });
    toc.append(a); links.push([a, h]);
  });
  q.addEventListener("input", () => {
    const v = q.value.trim().toLowerCase();
    links.forEach(([a, h]) => { a.style.display = !v || h.text.toLowerCase().includes(v) ? "" : "none"; });
  });
  const main = el("article", { class: "panel" });
  if (en) main.append(el("p", { class: "msg", id: "guideLangNote" }, GUIDE.lang === "en" ? "This is the English quick start. The full manual is available in Chinese only: switch the interface to Chinese to read it here." : "The user manual is written in Chinese. Section headings in the contents on the left jump to each part."));
  main.append(body);
  wrap.append(toc, main);
  box.append(wrap);
}

async function guideLoad(force) {
  const box = $("guideManual"); if (!box) return;
  if (GUIDE.loaded && !force) return;
  if (GUIDE.loading) return GUIDE.loading;
  box.innerHTML = "";
  box.append(el("p", { class: "small" }, guideEn() ? "Loading the manual…" : "正在读取使用手册…"));
  GUIDE.loading = (async () => {
    try {
      const r = await post("/api/guide/manual", { lang: typeof LANG !== "undefined" && LANG === "en" ? "en" : "zh" });
      if (!r.found) {
        box.innerHTML = "";
        box.append(el("p", { class: "msg err" }, guideEn() ? "The manual was not found. The Tutorials page still works." : "没有找到使用手册（docs/使用手册.md）。可以先看“教程”页，或到项目的 docs 文件夹里打开它。"));
        return;
      }
      GUIDE.text = r.text; GUIDE.lang = r.lang || "zh"; GUIDE.loaded = true;
      guideShowText(r.text);
      if (GUIDE.ui && GUIDE.ui.q.value.trim()) guideRenderList();   // 手册读完了：补上手册里的标题
    } catch (e) {
      box.innerHTML = "";
      box.append(el("p", { class: "msg err" }, (guideEn() ? "Could not read the manual: " : "读取使用手册失败：") + e.message));
    } finally { GUIDE.loading = null; }
  })();
  return GUIDE.loading;
}

// 打开页面：任务列表马上就有（离开再回来，还停在刚才看的地方）；手册在后台读，读完以后搜索也能找到手册里的标题
function guideOpen() {
  if (!GUIDE.ui) guideBuild();
  return guideLoad();
}
// 切换语言：任务和手册都换成另一种语言；正在看手册的，留在手册里
async function guideRelang() {
  if (!GUIDE.ui) return;
  const inManual = !GUIDE.ui.man.classList.contains("hidden");
  if (GUIDE.loading) await GUIDE.loading;
  GUIDE.heads = [];
  guideBuild();
  if (inManual) guideView("manual");
  await guideLoad(true);
}

if (typeof document !== "undefined" && typeof module === "undefined") {
  document.addEventListener("pageshown", (ev) => { if (ev.detail && ev.detail.name === "guide") guideOpen(); });
  document.addEventListener("langchange", () => { guideRelang(); });
  if (typeof matchMedia === "function") {   // 窗口变宽变窄：宽的时候列表总是展开，变窄时收成一行
    const mq = matchMedia(GUIDE_NARROW), f = () => { if (GUIDE.ui) GUIDE.ui.pick.open = !mq.matches; };
    if (mq.addEventListener) mq.addEventListener("change", f);
  }
}
if (typeof module !== "undefined") module.exports = { guideRender, guideSlug, guideInline, GUIDE_GROUPS, GUIDE_TASKS, guideTask, guideSearch };
