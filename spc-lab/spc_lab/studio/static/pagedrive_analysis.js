"use strict";
// AI 操作页面：这一组页面怎么填、怎么点（服务器一侧的参数清单在 spc_lab/studio/page_specs/g_analysis.py）。
// 用 pagedrive.js 里的 adGo / adSet / adCheck / adClickWait 等；每个工具写成 AI_DRIVERS[工具名] = async (act) => {...}，
// 填不上时 throw adErr(原因, true)（改在后台算），页面报错时 throw adErr(页面上的报错)。
Object.assign(AI_DRIVERS, {
});
