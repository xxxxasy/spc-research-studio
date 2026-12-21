"use strict";
// 页面最后加载：按顺序启动各模块。原来写在 index.html 末尾的内嵌脚本搬到这里，
// 这样页面的安全策略可以不再允许内嵌脚本（script-src 不带 'unsafe-inline'）。
// 每个模块单独启动：某一个出错（比如浏览器还拿着旧文件）也不会让整页停摆
for (const name of ["dockInit", "flowInit", "helpInit", "notebookInit", "initTabs", "causalInit", "methodInit", "healthInit", "paperInit", "reproInit", "knowledgeInit"]) {
  try { if (typeof window[name] === "function") window[name](); else console.warn("缺少模块：" + name + "（请关掉旧窗口重新启动控制台）"); }
  catch (e) { console.error(name, e); }
}
refreshDatasets().catch(() => {});
