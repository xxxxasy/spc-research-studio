"""生成给人看的审核材料（Markdown），放在 runs/<id>/review/。"""
from __future__ import annotations

import json
from typing import Any, Dict, List

CMD = "python -m spc_lab.orchestrator"


def _table(header: List[str], rows: List[List[Any]]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join("" if v is None else str(v) for v in r) + " |" for r in rows]
    return "\n".join(out)


def _fmt(x, nd=2):
    return "—" if x is None else f"{x:.{nd}f}"


def write_review(run, gate: str) -> None:
    d = run.dir / "review"
    d.mkdir(exist_ok=True)
    text = {"H0": _h0, "H1": _h1, "H2": _h2, "S5": _s5}[gate](run)
    (d / f"{gate}.md").write_text(text, encoding="utf-8")


def _footer(run, gate: str, extra: str = "") -> str:
    rid = run.state["run_id"]
    return (f"\n## 审核操作\n\n"
            f"- 批准：`{CMD} approve {rid} {gate} --by 你的名字 --note \"意见\"{extra}`\n"
            + (f"- 要求重新生成想法：`{CMD} revise {rid} {gate} --by 你的名字 --note \"修改意见\"`\n" if gate == "H1" else "")
            + f"- 驳回并停止：`{CMD} reject {rid} {gate} --by 你的名字 --note \"理由\"`\n"
            f"\n协议哈希：`{run.state['protocol_hash']}`\n")


def _h0(run) -> str:
    c = run.contract
    routing = ""
    try:
        desc = run.router.describe()
        routing = _table(["角色", "候选模型（按顺序）"],
                         [[r, " → ".join(f"{x['alias']}（{x['family']}）" for x in v)] for r, v in desc.items()])
    except Exception as e:  # 路由配置问题不阻止签署材料生成
        routing = f"（无法读取模型路由：{e}）"
    procs = _table(["#", "过程"], [[i, json.dumps(p, ensure_ascii=False)] for i, p in enumerate(c["process_grid"])])
    bases = _table(["基线"], [[json.dumps(b, ensure_ascii=False)] for b in c["baselines"]])
    return f"""# H0 研究契约签署

**课题**：{c['title']}

**研究问题**：{c['question']}

签署后契约文件只读，后续所有实验绑定下方协议哈希；修改契约需要新建运行。

## 实验设计

- 目标 ARL0：{c['target_arl0']}（所有方法各自校准，独立种子验证）
- 偏移网格 δ：{c['deltas']}；焦点区间：{c['focus_deltas']}
- 已知参数（方法可使用）：{c['known_parameters']}
- 筛选规模：{json.dumps(c['screening'], ensure_ascii=False)}
- 全量规模：{json.dumps(c['full'], ensure_ascii=False)}
- 预算：{json.dumps(c['budget'], ensure_ascii=False)}
- 根种子：{c['seed']}

### 过程网格
{procs}

### 基线
{bases}

### 判定规则（预先登记）
{json.dumps(c['decision_rule'], ensure_ascii=False, indent=1)}

## 模型分工
{routing}

模型模式：{_mode(run)}
""" + _footer(run, "H0")


def _mode(run) -> str:
    if run.state["llm"]["mock"]:
        return "离线模拟（不调用真实模型）"
    try:
        local = run.router.is_local_only()
    except Exception:
        local = False
    return "本地开源模型（不产生费用，数据不出本机）" if local else "包含云端模型，会产生费用"


def _h1(run) -> str:
    st = run.state
    lim = st["limitations"]
    lrows = [[l.get("id"), l.get("statement"), l.get("evidence_type"), l.get("how_to_test")] for l in lim["items"]]
    order = st.get("proposed_order", [])
    ideas = [run.idea(i) for i in order]
    irows = []
    for i in ideas:
        nv = i.get("novelty") or {}
        irows.append([i["id"], i.get("title"), ",".join(i.get("targets") or []), nv.get("novelty"),
                      nv.get("closest_known"), i.get("expected_gain"), i.get("risks")])
    detail = "\n\n".join(
        f"### {i['id']} {i.get('title')}\n\n- 机制：{i.get('mechanism')}\n- 统计量：{i.get('statistic')}\n"
        f"- 设计参数：{json.dumps(i.get('design_parameters'), ensure_ascii=False)}" for i in ideas)
    v = lim.get("verifier") or {}
    return f"""# H1 选定想法

## 局限清单（提取：{lim['by']['provider']}/{lim['by']['model']}；核验：{'通过' if v.get('sufficient') else '未通过'}）
{_table(['编号', '局限', '证据类型', '如何检验'], lrows)}

核验意见：{json.dumps(v.get('issues'), ensure_ascii=False)}

## 候选想法（按新颖性排序）

> 新颖性评分由模型基于已有知识给出，**未经文献检索核实**，请结合你对领域的了解判断。

{_table(['编号', '标题', '针对局限', '新颖性', '最接近的已知方法', '预期收益', '风险'], irows)}

{detail}
""" + _footer(run, "H1", " --select I1,I2")


def _h2(run) -> str:
    b = run.state["baselines"]
    s = b["sanity"]
    parts = [f"""# H2 确认基线

## 引擎数值自检
内置 EWMA(λ=0.1, h={2.814}) 在 iid N(0,1) 下：模拟 {_fmt(s['simulated'], 1)} ± {_fmt(s['mcse'], 1)}，
基准 {_fmt(s['reference'], 1)}（{s['source']}）→ {'通过' if s['ok'] else '未通过'}

## 基线结果（全量规模，各自校准到 ARL0={run.contract['target_arl0']}）
"""]
    for p in b["per_process"]:
        deltas = list(p["charts"][0]["arl1"].keys()) if p["charts"] else []
        rows = [[c["name"], _fmt(c["h"], 4), f"{_fmt(c['arl0'], 1)}±{_fmt(c['arl0_mcse'], 1)}", c["status"]]
                + [c["arl1"][d] for d in deltas] for c in p["charts"]]
        parts.append(f"### {p['process']}\n" + _table(["方法", "h", "ARL0", "在控状态"] + [f"δ={d}" for d in deltas], rows))
    if b["ic_problems"]:
        parts.append("\n**注意**：以下基线的在控验证不是 ok：" + "；".join(b["ic_problems"]))
    parts.append("\n请核对：基线是否齐全、参数是否为文献常用设置、在控是否都对齐目标 ARL0。")
    return "\n\n".join(parts) + _footer(run, "H2")


def _s5(run) -> str:
    parts = ["# S5 全量评估结果\n\nP2 阶段到此结束。通过闸门的想法将在 P3 进入消融、理论互校与写稿（届时设审核点 H3）。\n"]
    rows = []
    for i in run.state["ideas"]:
        g = (i.get("full") or {}).get("gate")
        rows.append([i["id"], i.get("title"), i["status"],
                     _fmt(g["primary"], 3) if g else "—", _fmt(g["lower_95"], 3) if g else "—",
                     len(g["significant_losses"]) if g else "—"])
    parts.append(_table(["想法", "标题", "状态", "主指标", "95% 下界", "显著变差单元数"], rows))
    for i in run.state["ideas"]:
        f = i.get("full")
        if not f:
            continue
        g = f["gate"]
        crow = [[c["process"], c["delta"], c["best_baseline"], _fmt(c["arl_base"]), _fmt(c["arl_new"]),
                 f"{c['r']:+.3f}±{c['se_r']:.3f}"] for c in g["cells"]]
        parts.append(f"\n## {i['id']} {i.get('title')}\n\n闸门：{'通过' if g['passed'] else '未通过'}；"
                     f"在控验证：{f['ic_status']}\n\n" +
                     _table(["过程", "δ", "最佳基线", "基线 ARL1", "新方法 ARL1", "相对改进±SE"], crow) +
                     f"\n\n评审意见（{f['critic']['_meta']['provider']}）：{f['critic'].get('assessment')}\n\n"
                     f"可支持的主张：{f['critic'].get('supported_claims')}\n\n"
                     f"不可支持的主张：{f['critic'].get('unsupported_claims')}\n\n"
                     f"建议的消融：{f['critic'].get('ablations_needed')}")
    return "\n".join(parts) + f"\n\n协议哈希：`{run.state['protocol_hash']}`\n"
