// Remove only recognizable bundled examples from older workspaces.
// User-authored records and results from real runs take precedence over example flags.
function cleanLegacyDemo(data) {
  if (!data || data.schema !== 1) return false;
  const before = JSON.stringify(data);
  const realExperimentIds = new Set((data.results || []).filter(r => r.source !== '示例' && r.runId !== 'demo').map(r => r.expId));
  data.results = (data.results || []).filter(r => r.source !== '示例' && r.runId !== 'demo');
  data.experiments = (data.experiments || []).filter(e => {
    if (e.example === true && !realExperimentIds.has(e.id)) return false;
    if (e.example === true && realExperimentIds.has(e.id)) e.example = false;
    return true;
  });
  const keptIds = new Set(data.experiments.map(e => e.id));
  data.queue = (data.queue || []).filter(j => keptIds.has(j.expId));
  data.datasets = (data.datasets || []).filter(d => !(d.id === 'data-demo' && d.example === true && !d.rows && d.name === 'NASA C-MAPSS · 实证方案' && d.source === '计划数据集，尚未上传' && d.status === '待准备' && d.preprocessing === '按发动机分组划分训练与测试；仅用训练集拟合标准化；按工况建模。'));
  const hash = value => { let h = 2166136261; for (const ch of String(value)) { h ^= ch.charCodeAt(0); h = Math.imul(h, 16777619); } return (h >>> 0).toString(16); };
  const stockSections = {'研究问题':'714b3c36','理论推导':'18e95ffb','实验设置':'32192ac7','结果分析':'9ddd9738','讨论':'9128cd4c','结论':'81292683','局限性':'801ca7dd','可复用表达':'a2d2c6f6'};
  data.notes = (data.notes || []).filter(n => {
    if (n.id !== 'note-demo') return true;
    n.expIds = (n.expIds || []).filter(id => keptIds.has(id));
    for (const [key, expected] of Object.entries(stockSections)) if (hash(n.sections?.[key] || '') === expected) delete n.sections[key];
    return n.title !== '传播型异常检测论文' || n.expIds.length > 0 || Object.values(n.sections || {}).some(value => String(value).trim());
  });
  const stockTasks = new Set(['t1|完成小偏移实验的 ARL₀ 独立验证','t2|补充重尾分布下的稳健性实验','t3|整理 C-MAPSS 数据划分与预处理','t4|明确传播型异常的研究问题']);
  data.tasks = (data.tasks || []).filter(t => !stockTasks.has(t.id + '|' + t.text));
  data.history = (data.history || []).filter(h => !(h.time === '示例' && h.title === '工作台已准备就绪'));
  if (data.project === '传播型过程异常的统计监测研究') data.project = '我的科研项目';
  if (!data.history.some(h => h.title === '更新论文阶段进度')) {
    const stockProgress = {'研究设计':70,'理论推导':35,'数值模拟':20,'实证分析':0,'论文写作':10};
    if ((data.stages || []).every(s => stockProgress[s.name] === s.progress)) for (const stage of data.stages) stage.progress = 0;
  }
  return before !== JSON.stringify(data);
}
