"""研究笔记本：研究方案、文献卡片、论文笔记、实验记录、待办与进度（原“SPC 研习台”工作台里有用的部分，搬进控制台）。

- 数据存成一个 JSON 文件：~/.spc-lab/notebook.json（可用环境变量 SPC_LAB_HOME 改目录，测试时用临时目录）。
  和 AI 助手的设置放在同一个文件夹；只在本机读写，写入时先写临时文件再替换，避免写一半损坏。
- 研究方案的模板、8 项人工核对、规格必填项和“逐次运行记录审计”照搬自原工作台（research.js / research-protocol.js），
  按控制台现在的默认值（单变量目标 ARL₀=370）做了小调整。
- 文献可以导入 Zotero 导出的 CSL JSON / RIS / BibTeX，也可以从本机 Zotero 桌面版的只读接口读取；
  文献卡片和论文笔记可导出为 Markdown，或写入你指定的 Obsidian 知识库子文件夹（单向，只覆盖本程序写过的文件）。
- 所有输入都检查类型和长度；出错时抛 InputError，网页显示中文原因。
"""
from __future__ import annotations

import base64
import io
import json
import math
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import securestore
from .api import InputError, bad_request

FORMAT = "spc-notebook"
VERSION = 1
MAX_ENTRIES = 3000
MAX_FILE_BYTES = 30 * 1024 * 1024
MAX_VERSIONS = 30          # 每个研究方案保留的历史版本数
MAX_RUN_AUDITS = 20        # 每个研究方案保留的逐次记录审计数
MAX_RUN_ROWS = 50000

_lock = threading.Lock()

# ====================================================================== 固定内容（从原工作台移植）
STAGES = ["研究设计", "理论推导", "数值模拟", "实证分析", "论文写作"]

PLAN_FIELDS = ["question", "design", "theory", "assumptions", "empirical", "checks", "limitations"]
PLAN_LABELS = {"question": "研究问题", "design": "实验设计", "theory": "理论推导草稿（待审）",
               "assumptions": "识别与模型假设", "empirical": "实证路线", "checks": "评价与复核",
               "limitations": "限制与未解决问题"}
# 研究规格里冻结前必须填写的项目
SPEC_LABELS = {
    "data_unit": "数据单位", "information_available_online": "在线可用信息",
    "dgp.family": "数据生成机制", "dgp.dimension_p": "变量维数", "dgp.phase1_m": "Phase I 样本量",
    "calibration.train_split": "训练划分", "calibration.calibration_split": "校准划分",
    "calibration.independent_validation_split": "独立验证划分",
    "calibration.complete_alarm_rule": "完整报警规则", "evaluation.run_length_unit": "运行长度单位",
    "evaluation.independent_replication_unit": "独立重复单位", "reproducibility.code_version": "代码版本",
    "faults.tau_delta": "故障时点 τ 与 δ 定义", "baselines": "基准方法与消融",
}
CHECKS = [
    ("definition", "定义、单位、δ 尺度及在线信息已明确"),
    ("split", "训练、调参、校准、独立验证已分离"),
    ("alarm", "完整报警系统与误报目标已确定"),
    ("uncertainty", "估计不确定性及外层 Phase I 重复已说明"),
    ("fairness", "基准的信息、标签与调参预算可比"),
    ("delay", "τ、延迟起算、运行长度单位与删失已定义"),
    ("empirical", "实证来源、设备/时间划分与预处理范围已核对"),
    ("evidence", "主张有证据链接，未验证内容保持待验证"),
]
CHECK_KEYS = [k for k, _ in CHECKS]
NOTE_SECTIONS = ["研究问题", "理论推导", "实验设置", "结果分析", "讨论", "结论", "局限性", "可复用表达"]
PAPER_STATUS = ["待读", "阅读中", "已阅读"]
LOG_STATUS = ["计划", "进行中", "已完成", "已放弃"]
PRIORITIES = ["普通", "优先"]
EVIDENCE_TAGS = ["原文事实", "作者报告", "推导/分析", "研究建议", "待验证"]

# 研究规范要点（摘自原工作台随附的“2026 SPC 研究规则 v1.1”，原文移到 docs/研究规范/）
RULES = [
    {"title": "维护证据链", "items": [
        "每个关键判断标为：原文事实、作者报告、推导/分析、研究建议、待验证；文献摘要里的性能宣称不等于独立复现。",
        "引用文献给出编号、DOI 和页码；找不到来源时标“待核验”，不生成假 DOI、作者、年份、表格值或引文。",
        "本地文献只是起点，不能据此断言全领域空白、最新最优或普遍优越；需要时检索权威来源并核验原文。"]},
    {"title": "建立方法闭环", "items": [
        "依次写出：工程问题 → 数据生成机制与可用信息 → 异常定义 → 方法与统计量 → 校准 → 评价 → 限制。",
        "说明 Phase I 训练、参数选择、阈值校准和 Phase II 在线计算各自可用的信息；拟合不得用未来故障标签。",
        "每项贡献对应可检查的算法、命题或实验；完整系统与组件消融、近邻方法比较一一对应。",
        "理论逐项核对维数、假设、有限样本/渐近范围、结论及反例。"]},
    {"title": "保证监控评价可比", "items": [
        "先定误报约束，再比较失控性能；按完整报警规则分别校准每种方法，报告独立验证的实际 ARL₀ 和蒙特卡洛误差。",
        "区分 ARL₀、MRL₀、单点误报率、窗口误报概率，不能互换；ARL=1/FAR 只在独立且风险恒定时成立。",
        "小样本研究要重复生成多份 Phase I 并重新拟合，报告条件在控性能，不只用一份参考样本。",
        "区分零状态、延后故障和稳态协议；τ 是第一条失控观测，延迟起算方式全程统一。",
        "保留无报警/删失记录，不丢弃未检出的运行；截断均值不冒充无截断 ARL。",
        "基准方法的训练信息、失控标签、调参预算和计算开销要对齐。"]},
    {"title": "实证与可复现", "items": [
        "填补、标准化、PCA、特征选择只在允许的训练信息上拟合；相邻窗口不能跨训练/测试泄漏。",
        "按设备或时间而不是随机行划分训练/测试；现场数据、重采样、注入故障分别报告。",
        "保存配置、版本/源文件哈希、随机种子、逐次 run_length/event/tau/horizon、校准记录和运行环境。"]},
]
# 修改已有手稿的分轮清单（可一键加入待办）
REVISION_CHECKLIST = [
    "R0 备份原稿，读完全文、表格源文件、实验配置与代码",
    "R1 数字核对：正文、摘要、结论中的每个数字回到表格或输出文件",
    "R2 方法与代码一致：数据生成、参数、样本量、故障定义与配置文件逐项对齐",
    "R3 论断边界：比较对象、显著性、外推范围、因果语义",
    "R4 文献：缺口表述与近邻工作不冲突；新增引文已从原文核验",
    "R5 结构与格式（目标期刊规范）",
    "R6 语言：术语统一，去掉套话，已好的句子不改",
    "R7 编译与格式检查，修复后重跑直到无错误",
    "R8 输出修改日志（位置、原文、改后、理由、证据）",
]


def _template(topic: str, kind: str) -> Dict[str, str]:
    """研究方案模板（本地规则生成，不调用 AI）。"""
    common_checks = ("分别报告 ARL₀、ARL₁、SDRL、蒙特卡洛标准误、截断比例和报警前误报；有延迟故障时报告条件检测延迟。"
                     "比较须保持数据生成、初始化、训练量和误报目标一致。不要用测试集选择最优参数。")
    if kind == "causal":
        return {
            "question": f"研究主题：{topic}。在工况差异存在时，过程干预效应是否变化？比较因果效应分数控制图与原始结果控制图。",
            "design": ("随机干预起步：X~N(0,I₅)，W~Bernoulli(0.5)，Y=X₁+0.5X₂+W[1+0.5tanh(X₁)+δ·I(t≥101)]+ε，ε~N(0,1)。"
                       "独立训练 2000、校准 2000；每批 100；δ=0.20,0.25,0.30,0.35,0.40,0.8,1.0（另设 δ=0 在控验证）；目标 ARL₀=200。"
                       "外部训练因果森林，监测双重稳健效应分数。负对照：仅改变 X 分布，条件效应不变。固定参考人群，避免人群构成导致平均效应变化。"
                       "可先用控制台“因果数据集”页按结构方程生成带真值的数据。"),
            "theory": ("推导草稿（待审）：τ(x)=E[Y(1)−Y(0)|X=x]。在一致性、可忽略性和重叠条件下，τ(x)=μ₁(x)−μ₀(x)。"
                       "令 ψ=μ₁(X)−μ₀(X)+W[Y−μ₁(X)]/e(X)−(1−W)[Y−μ₀(X)]/[1−e(X)]。当倾向模型或结果模型正确且满足正则条件时，E[ψ|X]=τ(X)。"
                       "采用独立训练或交叉拟合，构造批次平均效应分数并在独立在控数据上校准控制限。该等式不证明序贯误报保证；"
                       "还需处理时间依赖、估计误差及多重监测。"),
            "assumptions": "处理定义明确；一致性；无未测混杂或随机分配；0<e(X)<1；训练与评价分离；检查设备聚类和时间相关。因果森林不是因果识别假设的替代。",
            "empirical": ("映射 X（干预前协变量）、W（处理）、Y（结果）、时间、设备；按时间/设备分割。检查缺失、处理重叠、样本平衡。"
                          "记录树数、honesty、叶节点大小、折数和种子。比较原始 Y 图、风险调整残差图、效应分数图及已知真值 oracle；同一模拟数据重复评价。"),
            "checks": common_checks,
            "limitations": "控制台内置的是传统控制图和带真值的因果数据生成；因果森林训练、效应分数需外部执行，不能把基准模拟结果解释为因果森林结果。",
        }
    return {
        "question": f"研究主题：{topic}。先检验监测统计量是否能在给定误报水平下识别过程变化。",
        "design": ("先以已知均值 0、方差 1、独立正态的单值过程做基准测试（控制台“模拟与 ARL”“ARL 校准与扫描”页）；"
                   "δ=0.20,0.25,0.30,0.35,0.40,0.8,1.0（另设 δ=0 在控验证）；目标 ARL₀=370；Shewhart / EWMA / CUSUM。"
                   "此基准不是任意主题的完整实验，需要根据实际数据另建研究模型。"),
        "theory": ("推导草稿（待审）：独立正态且参数已知时，双侧 Shewhart 单点误报概率 α=2[1−Φ(L)]，ARL₀=1/α。"
                   "EWMA Zₜ=λXₜ+(1−λ)Zₜ₋₁，Z₀=μ₀；Var(Zₜ)=σ²λ/(2−λ)[1−(1−λ)^(2t)]。估计参数或存在自相关时不能直接沿用此 ARL 公式，需单独模拟校准。"),
        "assumptions": "合理子组或独立观测；明确故障发生时点；训练、校准与评价无泄漏；所用分布与实际过程相容。",
        "empirical": "确定结果列、时间列、设备列，先检查缺失与自相关。仅用训练段拟合预处理参数，冻结后用于校准与测试。用真实数据记录报警位置并与已知故障核对。",
        "checks": common_checks,
        "limitations": "模板是启动方案，不自动保证适用于输入主题；控制台不支持的模型需外部执行。理论草稿未经形式化证明或文献逐条核验。",
    }


def _guess_kind(topic: str) -> str:
    return "causal" if re.search(r"因果森林|处理效应|CATE|causal forest|treatment effect", topic, re.I) else "general"


# ====================================================================== 文件读写
def _home() -> Path:
    from .resources import user_home   # 当前账号的数据目录（单用户时就是 SPC_LAB_HOME，默认 ~/.spc-lab）
    return user_home()


def notebook_file() -> Path:
    return _home() / "notebook.json"


def _empty() -> Dict[str, Any]:
    return {"format": FORMAT, "version": VERSION,
            "project": {"name": "我的科研项目", "stages": [{"name": s, "progress": 0} for s in STAGES]},
            "entries": []}


def _load() -> Dict[str, Any]:
    f = notebook_file()
    try:
        raw = securestore.read_text(f)
    except FileNotFoundError:
        return _empty()
    except OSError as e:
        raise InputError(f"读不了笔记本文件 {f}：{e}")
    try:
        data = json.loads(raw)
    except ValueError:
        raise InputError(f"笔记本文件 {f} 内容损坏；请从备份恢复，或把它改名后重新开始")
    if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("entries"), list):
        raise InputError(f"笔记本文件 {f} 格式不对；请从备份恢复，或把它改名后重新开始")
    if not isinstance(data.get("project"), dict):
        data["project"] = _empty()["project"]
    return data


def _save(data: Dict[str, Any]) -> None:
    f = notebook_file()
    body = json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")
    if len(body) > MAX_FILE_BYTES:
        raise InputError("笔记本超过 30 MB 上限；请删掉一些条目，或导出备份后分成几个笔记本")
    try:
        securestore.write_bytes(f, body)   # 先写临时文件再替换；登录并加密时写成密文
    except OSError as e:
        raise InputError(f"保存笔记本失败（{f}）：{e}")


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M")


def _new_id(kind: str) -> str:
    return f"{kind}-{int(time.time() * 1000):x}-{secrets.token_hex(3)}"


# ====================================================================== 输入检查
def _text(d: Dict[str, Any], key: str, limit: int, label: str, required: bool = False, default: str = "") -> str:
    v = d.get(key, default)
    if v is None:
        v = ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        v = str(v)
    if not isinstance(v, str):
        raise InputError(f"「{label}」须为文字")
    v = v.replace("\r\n", "\n").strip()
    if len(v) > limit:
        raise InputError(f"「{label}」太长（最多 {limit} 字）")
    if required and not v:
        raise InputError(f"请填写「{label}」")
    return v


def _choice(d: Dict[str, Any], key: str, options: List[str], label: str) -> str:
    v = d.get(key) or options[0]
    if v not in options:
        raise InputError(f"「{label}」须为 {'、'.join(options)} 之一")
    return v


def _textdict(d: Any, keys: List[str], labels: Dict[str, str], limit: int, what: str) -> Dict[str, str]:
    if d is None:
        d = {}
    if not isinstance(d, dict):
        raise InputError(f"{what}格式不对")
    return {k: _text(d, k, limit, labels.get(k, k)) for k in keys}


def _clean_plan(d: Dict[str, Any]) -> Dict[str, Any]:
    checked = d.get("checked") or {}
    if not isinstance(checked, dict):
        raise InputError("人工核对项格式不对")
    return {
        "topic": _text(d, "topic", 300, "研究主题", required=True),
        "plan_kind": _choice(d, "plan_kind", ["general", "causal"], "模板路线"),
        "content": _textdict(d.get("content"), PLAN_FIELDS, PLAN_LABELS, 16000, "方案内容"),
        "spec": _textdict(d.get("spec"), list(SPEC_LABELS), SPEC_LABELS, 1000, "研究规格"),
        "checked": {k: bool(checked.get(k)) for k in CHECK_KEYS},
        "claims": _text(d, "claims", 16000, "主张—证据表"),
    }


# 导入题录时按这些长度截断（手动保存时超长会提示）
PAPER_LIMITS = {"title": 500, "author": 2000, "venue": 300, "doi": 300, "url": 600, "tags": 300, "abstract": 8000,
                "zotero_key": 40}


def _clean_paper(d: Dict[str, Any]) -> Dict[str, Any]:
    year = d.get("year", "")
    if year not in ("", None):
        try:
            year = int(str(year).strip())
        except ValueError:
            raise InputError("「年份」须为整数")
        if not 1800 <= year <= 2100:
            raise InputError("「年份」须在 1800–2100 之间")
    else:
        year = ""
    out = {"title": _text(d, "title", 500, "论文标题", required=True),
           "author": _text(d, "author", 2000, "作者"), "year": year,
           "venue": _text(d, "venue", 300, "期刊/会议"), "doi": _text(d, "doi", 300, "DOI"),
           "url": _text(d, "url", 600, "链接"), "tags": _text(d, "tags", 300, "标签"),
           "status": _choice(d, "status", PAPER_STATUS, "阅读状态"),
           "abstract": _text(d, "abstract", 8000, "摘要"),
           "method": _text(d, "method", 8000, "研究方法"), "conclusion": _text(d, "conclusion", 8000, "研究结论"),
           "theory": _text(d, "theory", 8000, "理论推导"), "experiment": _text(d, "experiment", 8000, "实验设计"),
           "dataset": _text(d, "dataset", 8000, "实证数据集"), "notes": _text(d, "notes", 16000, "自由笔记"),
           "zotero_key": _text(d, "zotero_key", 40, "Zotero 条目键"),
           "source": _choice(d, "source", ["手动", "Zotero", "文件导入"], "来源")}
    if out["zotero_key"] and not re.fullmatch(r"[A-Za-z0-9:_-]{1,40}", out["zotero_key"]):
        raise InputError("Zotero 条目键格式不对")
    return out


def _clean_note(d: Dict[str, Any]) -> Dict[str, Any]:
    return {"title": _text(d, "title", 300, "笔记标题", required=True),
            "sections": _textdict(d.get("sections"), NOTE_SECTIONS, {}, 16000, "论文笔记章节"),
            "linked": _text(d, "linked", 4000, "关联实验与证据")}


def _clean_log(d: Dict[str, Any]) -> Dict[str, Any]:
    date = _text(d, "date", 20, "日期")
    if date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise InputError("「日期」格式应为 2026-12-14")
    return {"title": _text(d, "title", 300, "实验名称", required=True), "date": date,
            "status": _choice(d, "status", LOG_STATUS, "状态"),
            "purpose": _text(d, "purpose", 4000, "目的与假设"), "setup": _text(d, "setup", 8000, "设置与参数"),
            "seed": _text(d, "seed", 100, "随机种子"), "code_version": _text(d, "code_version", 200, "代码版本"),
            "result": _text(d, "result", 16000, "结果"), "conclusion": _text(d, "conclusion", 8000, "结论与下一步"),
            "tags": _text(d, "tags", 300, "标签"), "plan_id": _text(d, "plan_id", 60, "关联研究方案")}


def _clean_task(d: Dict[str, Any]) -> Dict[str, Any]:
    due = _text(d, "due", 20, "截止日期")
    if due and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
        raise InputError("「截止日期」格式应为 2026-12-14")
    return {"text": _text(d, "text", 500, "待办内容", required=True),
            "stage": _choice(d, "stage", STAGES, "研究阶段"),
            "priority": _choice(d, "priority", PRIORITIES, "优先级"),
            "done": bool(d.get("done")), "due": due}


CLEANERS = {"plan": _clean_plan, "paper": _clean_paper, "note": _clean_note, "log": _clean_log, "task": _clean_task}
KIND_LABELS = {"plan": "研究方案", "paper": "文献", "note": "论文笔记", "log": "实验记录", "task": "待办"}


def _kind(req: Dict[str, Any]) -> str:
    k = req.get("kind")
    if not isinstance(k, str) or k not in CLEANERS:
        raise InputError("条目类型须为 研究方案、文献、论文笔记、实验记录、待办 之一")
    return k


# ====================================================================== 研究方案：规格检查
def plan_issues(p: Dict[str, Any]) -> List[str]:
    """冻结前还缺的项目（照搬原工作台 Protocol.audit 的口径）。"""
    issues = [f"待补充：{label}" for key, label in SPEC_LABELS.items() if not str(p.get("spec", {}).get(key, "")).strip()]
    issues += [f"待人工核对：{label}" for key, label in CHECKS if not p.get("checked", {}).get(key)]
    return issues


def _decorate(e: Dict[str, Any]) -> Dict[str, Any]:
    if e.get("kind") == "plan":
        e = dict(e)
        e["issues"] = plan_issues(e)
        e["version_count"] = len(e.get("versions") or [])
        e.pop("versions", None)  # 历史版本只在单条读取时返回，列表里不带，省流量
    return e


# ====================================================================== 接口
def list_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """全部条目（可按类型筛选）+ 项目信息 + 固定的选项与规范要点。"""
    kind = req.get("kind")
    if kind is not None and (not isinstance(kind, str) or kind not in CLEANERS):
        raise InputError("条目类型不对")
    with _lock:
        data = _load()
    entries = [_decorate(e) for e in data["entries"] if kind is None or e.get("kind") == kind]
    entries.sort(key=lambda e: e.get("updated", ""), reverse=True)
    counts = {k: sum(1 for e in data["entries"] if e.get("kind") == k) for k in CLEANERS}
    return {"entries": entries, "counts": counts, "project": data["project"], "file": str(notebook_file()),
            "options": {"stages": STAGES, "plan_fields": PLAN_FIELDS, "plan_labels": PLAN_LABELS,
                        "spec_labels": SPEC_LABELS, "checks": CHECKS, "note_sections": NOTE_SECTIONS,
                        "paper_status": PAPER_STATUS, "log_status": LOG_STATUS, "priorities": PRIORITIES,
                        "evidence_tags": EVIDENCE_TAGS, "rules": RULES, "revision_checklist": REVISION_CHECKLIST}}


def get_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """单条（研究方案带历史版本）。"""
    eid = _text(req, "id", 80, "条目编号", required=True)
    with _lock:
        data = _load()
    for e in data["entries"]:
        if e.get("id") == eid:
            out = dict(e)
            if out.get("kind") == "plan":
                out["issues"] = plan_issues(out)
            return {"entry": out}
    raise InputError("找不到这个条目（可能已被删除）")


def save_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """新建或修改一条。研究方案的内容改动会保存为新版本（旧版本留在历史里），并解除冻结。"""
    src = req.get("entry")
    if not isinstance(src, dict):
        raise InputError("请求里缺少条目内容")
    kind = _kind(src)
    clean = CLEANERS[kind](src)
    eid = src.get("id")
    reason = _text(req, "reason", 500, "修改原因")
    with _lock:
        data = _load()
        entries = data["entries"]
        if eid:
            old = next((e for e in entries if e.get("id") == eid), None)
            if old is None:
                raise InputError("找不到要修改的条目（可能已被删除）")
            if old.get("kind") != kind:
                raise InputError("不能改变条目的类型")
            new = dict(old)
            if kind == "plan":
                changed = any(old.get(k) != clean[k] for k in clean)
                if changed:
                    prior = {k: v for k, v in old.items() if k not in ("versions", "runs")}
                    new["versions"] = (list(old.get("versions") or []) + [prior])[-MAX_VERSIONS:]
                    new["version"] = int(old.get("version", 1)) + 1
                    new["frozen"] = False
                    new["frozen_at"] = ""
                    new["reason"] = reason or "（未写修改原因）"
            new.update(clean)
            new["updated"] = _now()
            entries[entries.index(old)] = new
        else:
            if len(entries) >= MAX_ENTRIES:
                raise InputError(f"笔记本最多 {MAX_ENTRIES} 条；请先删掉一些")
            new = {"id": _new_id(kind), "kind": kind, **clean, "created": _now(), "updated": _now()}
            if kind == "plan":
                new.update(version=1, frozen=False, frozen_at="", reason="新建", versions=[], runs=[])
            entries.append(new)
        _save(data)
    return {"entry": _decorate(new)}


def delete_api(req: Dict[str, Any]) -> Dict[str, Any]:
    ids = req.get("ids")
    if ids is None:
        ids = [req.get("id")]
    if not isinstance(ids, list) or not ids or len(ids) > MAX_ENTRIES or not all(isinstance(i, str) and i for i in ids):
        raise InputError("请指定要删除的条目")
    with _lock:
        data = _load()
        before = len(data["entries"])
        data["entries"] = [e for e in data["entries"] if e.get("id") not in set(ids)]
        removed = before - len(data["entries"])
        if not removed:
            raise InputError("找不到要删除的条目（可能已被删除）")
        _save(data)
    return {"removed": removed}


def project_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """项目名称与五个研究阶段的进度。"""
    name = _text(req, "name", 120, "项目名称", required=True)
    stages = req.get("stages")
    if not isinstance(stages, list) or len(stages) != len(STAGES):
        raise InputError("研究阶段进度格式不对")
    out = []
    for s, want in zip(stages, STAGES):
        if not isinstance(s, dict) or s.get("name") != want:
            raise InputError("研究阶段进度格式不对")
        try:
            pr = int(s.get("progress", 0))
        except (TypeError, ValueError):
            raise InputError("进度须为 0–100 的整数")
        if not 0 <= pr <= 100:
            raise InputError("进度须为 0–100 的整数")
        out.append({"name": want, "progress": pr})
    with _lock:
        data = _load()
        data["project"] = {"name": name, "stages": out}
        _save(data)
    return {"project": data["project"]}


def template_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """按主题生成研究方案模板（不保存；网页填好后再调 save）。"""
    topic = _text(req, "topic", 300, "研究主题", required=True)
    kind = req.get("plan_kind") or "auto"
    if kind not in ("auto", "general", "causal"):
        raise InputError("模板路线须为 auto、general 或 causal")
    if kind == "auto":
        kind = _guess_kind(topic)
    return {"entry": {"kind": "plan", "topic": topic, "plan_kind": kind, "content": _template(topic, kind),
                      "spec": {k: "" for k in SPEC_LABELS}, "checked": {},
                      "claims": "研究建议：模板为初始设计。\n待验证：方法性能、识别假设、理论命题与实证有效性。\n尚无主题方法的真实实验结果。"}}


def freeze_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """冻结研究规格：必填项和人工核对都齐了才冻结。冻结只说明信息齐全，不证明方法有效。"""
    eid = _text(req, "id", 80, "条目编号", required=True)
    with _lock:
        data = _load()
        p = next((e for e in data["entries"] if e.get("id") == eid and e.get("kind") == "plan"), None)
        if p is None:
            raise InputError("找不到这个研究方案")
        issues = plan_issues(p)
        if issues:
            return {"frozen": False, "issues": issues}
        p["frozen"], p["frozen_at"], p["updated"] = True, _now(), _now()
        _save(data)
    return {"frozen": True, "issues": [], "entry": _decorate(p)}


# ---------------------------------------------------------------------- 逐次运行记录审计
def audit_runs(rows: Any) -> List[Dict[str, Any]]:
    """按 方法 / 场景 / 状态 / Phase I 编号 分组汇总逐次运行长度（照搬原工作台 Protocol.auditRuns）。

    每条：method、scenario、state（IC/OC）、run_length、event、horizon；OC 另有 tau；phase1_id 可选。
    未报警的 run_length 必须等于 horizon；同组 horizon 和 tau 必须一致。报告受限均值、SD、MCSE、删失率、
    报警前误报比例和受限条件延迟（CED），不估计截断以外的尾部。
    """
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_RUN_ROWS:
        raise InputError(f"逐次记录须为 1–{MAX_RUN_ROWS} 条")
    groups: Dict[str, List[Dict[str, Any]]] = {}
    order: List[str] = []

    def is_int(v):
        return isinstance(v, int) and not isinstance(v, bool)

    for r in rows:
        ok = (isinstance(r, dict) and isinstance(r.get("method"), str) and r["method"]
              and isinstance(r.get("scenario"), str) and r.get("state") in ("IC", "OC")
              and isinstance(r.get("event"), bool) and is_int(r.get("horizon")) and r["horizon"] >= 1
              and is_int(r.get("run_length")) and 1 <= r["run_length"] <= r["horizon"]
              and (r["event"] or r["run_length"] == r["horizon"]))
        if not ok:
            raise InputError("逐次记录口径无效：检查 method / scenario / state / run_length / event / horizon")
        if r["state"] == "OC" and not (is_int(r.get("tau")) and 1 <= r["tau"] <= r["horizon"]):
            raise InputError("失控（OC）记录须提供有效的 τ（tau）")
        key = json.dumps([r["method"], r["scenario"], r["state"], r.get("phase1_id")], ensure_ascii=False)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(r)
    out = []
    for key in order:
        rs = groups[key]
        r0 = rs[0]
        tau = r0.get("tau") if r0["state"] == "OC" else None
        if any(x["horizon"] != r0["horizon"] or (x.get("tau") if x["state"] == "OC" else None) != tau for x in rs):
            raise InputError(f"「{r0['method']} · {r0['scenario']}」组内时域或 τ 不一致，不能混在一起汇总")
        vals = [x["run_length"] for x in rs]
        n = len(vals)
        m = sum(vals) / n
        sd = math.sqrt(sum((v - m) ** 2 for v in vals) / (n - 1)) if n > 1 else None
        item = {"method": r0["method"], "scenario": r0["scenario"], "state": r0["state"],
                "phase1_id": r0.get("phase1_id"), "n": n, "horizon": r0["horizon"], "tau": tau,
                "restricted_mean": m, "sd": sd, "mcse": None if sd is None else sd / math.sqrt(n),
                "censored": sum(1 for x in rs if not x["event"]) / n,
                "prechange_false_alarm": None, "restricted_ced": None, "survivors": None}
        if r0["state"] == "OC":
            surv = [x for x in rs if x["run_length"] >= tau]
            item["prechange_false_alarm"] = sum(1 for x in rs if x["event"] and x["run_length"] < tau) / n
            item["survivors"] = len(surv)
            if surv:
                item["restricted_ced"] = sum(x["run_length"] - tau + 1 for x in surv) / len(surv)
        out.append(item)
    return out


def runs_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """导入外部或引擎生成的 spc-runs/1 逐次运行记录，审计后挂到研究方案上（只存汇总，不存逐条记录）。"""
    eid = _text(req, "id", 80, "研究方案编号", required=True)
    d = req.get("data")
    if not isinstance(d, dict) or d.get("schema") != "spc-runs/1":
        raise InputError("文件不是 spc-runs/1 逐次运行记录（可用 python -m spc_lab.engine run 配置.json -o 结果.json --runs 记录.json 生成）")
    code_version = _text(d, "codeVersion", 300, "代码版本")
    environment = _text(d, "environment", 300, "运行环境")
    if not code_version or not environment:
        raise InputError("逐次记录缺少代码版本（codeVersion）或运行环境（environment）")
    summary = audit_runs(d.get("runs"))
    with _lock:
        data = _load()
        p = next((e for e in data["entries"] if e.get("id") == eid and e.get("kind") == "plan"), None)
        if p is None:
            raise InputError("找不到这个研究方案")
        note = ""
        if d.get("planId") not in (None, "", eid) or (d.get("planVersion") not in (None, "") and d.get("planVersion") != p.get("version")):
            note = f"记录里写的方案是 {d.get('planId')} v{d.get('planVersion')}，与当前方案 v{p.get('version')} 不一致，请确认是否对应"
        audit = {"time": _now(), "plan_version": p.get("version", 1), "frozen": bool(p.get("frozen")),
                 "code_version": code_version, "environment": environment, "rows": len(d["runs"]),
                 "summary": summary, "note": note}
        p["runs"] = (list(p.get("runs") or []) + [audit])[-MAX_RUN_AUDITS:]
        p["updated"] = _now()
        _save(data)
    return {"audit": audit, "entry": _decorate(p)}


# ---------------------------------------------------------------------- 文献导入（CSL JSON / RIS / BibTeX）
def _authors_csl(lst: Any) -> str:
    out = []
    for a in lst if isinstance(lst, list) else []:
        if isinstance(a, dict):
            name = a.get("literal") or " ".join(x for x in (a.get("given"), a.get("family")) if x)
            if name:
                out.append(str(name))
    return "; ".join(out)


def parse_csl(text: str) -> List[Dict[str, Any]]:
    try:
        data = json.loads(text)
    except ValueError:
        raise InputError("CSL JSON 解析失败：请在 Zotero 里用“导出 → CSL JSON”")
    if isinstance(data, dict):
        data = data.get("items", [data])
    if not isinstance(data, list):
        raise InputError("CSL JSON 应为条目列表")
    out = []
    for it in data:
        if not isinstance(it, dict) or not it.get("title"):
            continue
        year = ""
        parts = (it.get("issued") or {}).get("date-parts") if isinstance(it.get("issued"), dict) else None
        if isinstance(parts, list) and parts and isinstance(parts[0], list) and parts[0]:
            year = parts[0][0]
        out.append({"title": str(it.get("title")), "author": _authors_csl(it.get("author")), "year": year,
                    "venue": str(it.get("container-title") or ""), "doi": str(it.get("DOI") or ""),
                    "url": str(it.get("URL") or ""), "abstract": str(it.get("abstract") or "")})
    return out


def parse_ris(text: str) -> List[Dict[str, Any]]:
    out, cur = [], None
    for line in text.splitlines():
        m = re.match(r"^([A-Z][A-Z0-9])  -\s?(.*)$", line.rstrip())
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            cur = {"authors": [], "kw": []}
        elif cur is None:
            continue
        elif tag == "ER":
            if cur.get("title"):
                out.append({"title": cur["title"], "author": "; ".join(cur["authors"]), "year": cur.get("year", ""),
                            "venue": cur.get("venue", ""), "doi": cur.get("doi", ""), "url": cur.get("url", ""),
                            "abstract": cur.get("abstract", ""), "tags": "、".join(cur["kw"])})
            cur = None
        elif tag in ("TI", "T1") and not cur.get("title"):
            cur["title"] = val
        elif tag in ("AU", "A1"):
            cur["authors"].append(val)
        elif tag in ("PY", "Y1", "DA") and not cur.get("year"):
            y = re.search(r"\d{4}", val)
            if y:
                cur["year"] = int(y.group(0))
        elif tag in ("JO", "T2", "JF") and not cur.get("venue"):
            cur["venue"] = val
        elif tag == "DO":
            cur["doi"] = val
        elif tag == "UR" and not cur.get("url"):
            cur["url"] = val
        elif tag == "AB":
            cur["abstract"] = val
        elif tag == "KW":
            cur["kw"].append(val)
    return out


def parse_bibtex(text: str) -> List[Dict[str, Any]]:
    out = []
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,\s]*)\s*,", text):
        if m.group(1).lower() in ("comment", "string", "preamble"):
            continue
        # 找到这条记录的结尾（花括号配对）
        i, depth = m.end(), 1
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        body = text[m.end():i - 1]
        fields: Dict[str, str] = {}
        for f in re.finditer(r"(\w+)\s*=\s*", body):
            j = f.end()
            if j >= len(body):
                break
            if body[j] == "{":
                k, depth2 = j + 1, 1
                while k < len(body) and depth2:
                    depth2 += {"{": 1, "}": -1}.get(body[k], 0)
                    k += 1
                val = body[j + 1:k - 1]
            elif body[j] == '"':
                k = body.find('"', j + 1)
                val = body[j + 1:k if k > 0 else len(body)]
            else:
                val = re.match(r"[^,\s}]*", body[j:]).group(0)
            fields.setdefault(f.group(1).lower(), re.sub(r"[{}]", "", re.sub(r"\s+", " ", val)).strip())
        if not fields.get("title"):
            continue
        y = re.search(r"\d{4}", fields.get("year", "") or fields.get("date", ""))
        out.append({"title": fields["title"], "author": fields.get("author", "").replace(" and ", "; "),
                    "year": int(y.group(0)) if y else "", "venue": fields.get("journal") or fields.get("booktitle", ""),
                    "doi": fields.get("doi", ""), "url": fields.get("url", ""), "abstract": fields.get("abstract", ""),
                    "tags": fields.get("keywords", "")})
    return out


def _norm_title(t: str) -> str:
    return re.sub(r"[\W_]+", "", t.lower())


def _merge_papers(items: List[Dict[str, Any]], source: str) -> Dict[str, int]:
    """按 Zotero 键、DOI、标题去重；已有卡片只补全题录字段，不动你的阅读笔记。"""
    added = updated = skipped = 0
    with _lock:
        data = _load()
        papers = [e for e in data["entries"] if e.get("kind") == "paper"]
        for raw in items:
            try:
                clean = _clean_paper({**{k: (v[:PAPER_LIMITS.get(k, 300)].strip() if isinstance(v, str) else v)
                                         for k, v in raw.items()}, "source": source})
            except InputError:
                skipped += 1
                continue
            doi = clean["doi"].lower()
            hit = next((p for p in papers if (clean["zotero_key"] and p.get("zotero_key") == clean["zotero_key"])
                        or (doi and p.get("doi", "").lower() == doi)
                        or _norm_title(p.get("title", "")) == _norm_title(clean["title"])), None)
            if hit is None:
                if len(data["entries"]) >= MAX_ENTRIES:
                    skipped += 1
                    continue
                new = {"id": _new_id("paper"), "kind": "paper", **clean, "created": _now(), "updated": _now()}
                data["entries"].append(new)
                papers.append(new)
                added += 1
            else:
                before = dict(hit)
                for k in ("title", "author", "year", "venue", "doi", "url", "zotero_key"):
                    if clean[k] not in ("", None):
                        hit[k] = clean[k]
                for k in ("abstract", "tags"):
                    if clean[k] and not hit.get(k):
                        hit[k] = clean[k]
                if hit != before:
                    hit["updated"] = _now()
                    updated += 1
        _save(data)
    return {"added": added, "updated": updated, "skipped": skipped}


def import_refs_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """导入文献文件内容（网页读文件后把文字发过来）。fmt：auto / csl / ris / bibtex。"""
    text = req.get("text")
    if not isinstance(text, str) or not text.strip():
        raise InputError("文件是空的")
    if len(text) > 8 * 1024 * 1024:
        raise InputError("文献文件太大（最多 8 MB）")
    fmt = req.get("fmt") or "auto"
    if fmt not in ("auto", "csl", "ris", "bibtex"):
        raise InputError("文献格式须为 CSL JSON、RIS 或 BibTeX")
    s = text.lstrip("﻿").lstrip()
    if fmt == "auto":
        fmt = ("csl" if s[:1] in "[{" else "ris" if re.match(r"TY  -", s)
               else "bibtex" if re.search(r"@\w+\s*\{", s[:5000]) else "")
        if not fmt:
            raise InputError("认不出文献格式；请用 Zotero 导出 CSL JSON、RIS 或 BibTeX")
    items = {"csl": parse_csl, "ris": parse_ris, "bibtex": parse_bibtex}[fmt](s)
    if not items:
        raise InputError("文件里没有找到带标题的文献条目")
    if len(items) > MAX_ENTRIES:
        raise InputError(f"一次最多导入 {MAX_ENTRIES} 条文献")
    return {"format": fmt, "found": len(items), **_merge_papers(items, "文件导入")}


# ---------------------------------------------------------------------- 本机 Zotero（只读）
ZOTERO_BASE = "http://127.0.0.1:23119/api/users/0/"


def _zotero_get(route: str) -> Any:
    """读本机 Zotero 桌面版的官方本地接口（只读；需在 Zotero 设置 → 高级里允许其他应用通信）。"""
    from . import demo
    demo.guard("zotero", InputError)   # 在线演示：连不到访客电脑上的 Zotero
    req = urllib.request.Request(ZOTERO_BASE + route, headers={"Zotero-API-Version": "3"})
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            body = res.read(20_000_001)
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise InputError("Zotero 拒绝访问：请在 Zotero 设置 → 高级里开启“允许此计算机上的其他应用程序与 Zotero 通信”")
        raise InputError(f"Zotero 接口返回 HTTP {e.code}")
    except (urllib.error.URLError, OSError):
        raise InputError("连不上本机 Zotero：请先打开 Zotero 桌面版（7.0 以上），并开启本地接口")
    if len(body) > 20_000_000:
        raise InputError("Zotero 返回的数据太大，请选一个小一点的文献集")
    try:
        return json.loads(body)
    except ValueError:
        raise InputError("Zotero 返回的内容看不懂")


def zotero_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """action=collections 列出文献集；action=import 导入某个文献集（collection 为空则全部个人文献）。"""
    action = req.get("action")
    if action == "collections":
        rows = _zotero_get("collections?format=json&limit=100")
        cols = [{"key": r.get("key"), "name": (r.get("data") or {}).get("name") or r.get("key")}
                for r in rows if isinstance(r, dict) and r.get("key")]
        return {"collections": sorted(cols, key=lambda c: c["name"])}
    if action != "import":
        raise bad_request("Zotero 的操作")
    key = req.get("collection") or ""
    if key and not re.fullmatch(r"[A-Z0-9]{8}", str(key)):
        raise InputError("Zotero 文献集键格式不对")
    route = (f"collections/{key}/items/top" if key else "items/top") + "?format=json&limit=100"
    items, start = [], 0
    while True:
        rows = _zotero_get(route + f"&start={start}")
        if not isinstance(rows, list) or not rows:
            break
        items += rows
        start += len(rows)
        if len(rows) < 100 or len(items) >= MAX_ENTRIES:
            break
    papers = []
    for it in items:
        d = (it or {}).get("data") or {}
        if d.get("itemType") in ("attachment", "note", "annotation") or d.get("deleted") or not d.get("title"):
            continue
        y = re.search(r"\d{4}", d.get("date") or "")
        papers.append({"title": d["title"],
                       "author": "; ".join(c.get("name") or " ".join(x for x in (c.get("firstName"), c.get("lastName")) if x)
                                           for c in d.get("creators") or [] if isinstance(c, dict)),
                       "year": int(y.group(0)) if y else "", "venue": d.get("publicationTitle") or d.get("proceedingsTitle") or "",
                       "doi": d.get("DOI") or "", "url": d.get("url") or "", "abstract": d.get("abstractNote") or "",
                       "tags": "、".join(t.get("tag", "") for t in d.get("tags") or [] if isinstance(t, dict) and t.get("tag")),
                       "zotero_key": str(it.get("key") or d.get("key") or "")})
    if not papers:
        raise InputError("这个文献集里没有可导入的条目")
    return {"found": len(papers), **_merge_papers(papers, "Zotero")}


# ---------------------------------------------------------------------- Markdown / BibTeX 导出
def _safe_name(s: str) -> str:
    s = re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|\n\r\t]+', " ", s)).strip(" .")
    return (s or "未命名")[:80]


def markdown(e: Dict[str, Any]) -> str:
    k = e.get("kind")
    mark = f"<!-- SPC-NOTEBOOK:{e.get('id')} -->\n"
    if k == "paper":
        meta = [("作者", e.get("author")), ("年份", e.get("year")), ("期刊/会议", e.get("venue")), ("DOI", e.get("doi")),
                ("链接", e.get("url")), ("标签", e.get("tags")), ("阅读状态", e.get("status"))]
        if e.get("zotero_key"):
            meta.append(("Zotero", f"zotero://select/library/items/{e['zotero_key'].split(':')[-1]}"))
        out = f"# {e.get('title')}\n\n{mark}\n" + "".join(f"- {a}：{b}\n" for a, b in meta if b not in ("", None)) + "\n"
        for key, label in [("abstract", "摘要"), ("method", "研究方法"), ("conclusion", "研究结论"), ("theory", "理论推导"),
                           ("experiment", "实验设计"), ("dataset", "实证数据集"), ("notes", "自由笔记")]:
            out += f"## {label}\n\n{e.get(key) or '待补充'}\n\n"
        return out
    if k == "note":
        out = f"# {e.get('title')}\n\n{mark}\n"
        for s in NOTE_SECTIONS:
            out += f"## {s}\n\n{(e.get('sections') or {}).get(s) or '待补充'}\n\n"
        return out + f"## 关联实验与证据\n\n{e.get('linked') or '待补充'}\n"
    if k == "plan":
        out = (f"# {e.get('topic')}\n\n{mark}\n方案 {e.get('id')} · v{e.get('version', 1)} · "
               f"{'规格已冻结（' + str(e.get('frozen_at')) + '）' if e.get('frozen') else '草稿'}\n\n"
               "来源：本地模板与人工修订，未调用 AI。冻结只表示必填信息与人工核对已完成，不证明方法有效。\n\n")
        for f in PLAN_FIELDS:
            out += f"## {PLAN_LABELS[f]}\n\n{(e.get('content') or {}).get(f) or '待补充'}\n\n"
        out += "## 研究规格\n\n" + "".join(f"- {label}：{(e.get('spec') or {}).get(key) or '（未填）'}\n"
                                         for key, label in SPEC_LABELS.items())
        issues = plan_issues(e)
        out += "\n## 待核对\n\n" + ("".join(f"- {i}\n" for i in issues) if issues else "- 必填与人工核对已齐全\n")
        out += f"\n## 主张—证据\n\n{e.get('claims') or '待补充'}\n"
        for a in e.get("runs") or []:
            out += (f"\n## 逐次运行记录审计（{a['time']}，对应 v{a['plan_version']}，{a['rows']} 条）\n\n"
                    f"代码版本：{a['code_version']}；环境：{a['environment']}\n\n"
                    "| 方法 | 场景 | 状态 | n | 受限均值 | MCSE | 删失率 | 受限 CED |\n|---|---|---|---|---|---|---|---|\n")
            for s in a["summary"]:
                f2 = lambda v: "—" if v is None else (f"{v:.3f}" if isinstance(v, float) else str(v))
                out += (f"| {s['method']} | {s['scenario']} | {s['state']} | {s['n']} | {f2(s['restricted_mean'])} | "
                        f"{f2(s['mcse'])} | {f2(s['censored'])} | {f2(s['restricted_ced'])} |\n")
        return out
    if k == "log":
        out = f"# {e.get('title')}\n\n{mark}\n- 日期：{e.get('date') or '—'}\n- 状态：{e.get('status')}\n"
        out += f"- 随机种子：{e.get('seed') or '—'}\n- 代码版本：{e.get('code_version') or '—'}\n- 标签：{e.get('tags') or '—'}\n\n"
        for key, label in [("purpose", "目的与假设"), ("setup", "设置与参数"), ("result", "结果"), ("conclusion", "结论与下一步")]:
            out += f"## {label}\n\n{e.get(key) or '待补充'}\n\n"
        return out
    return f"- [{'x' if e.get('done') else ' '}] {e.get('text')}（{e.get('stage')}{'，优先' if e.get('priority') == '优先' else ''}）\n"


def _md_name(e: Dict[str, Any]) -> str:
    title = e.get("title") or e.get("topic") or e.get("text") or e.get("id")
    folder = {"paper": "文献阅读", "note": "论文写作", "plan": "研究方案", "log": "实验记录", "task": "待办"}[e["kind"]]
    return f"{folder}/{_safe_name(str(title))}.md"


def markdown_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """一条导出为 Markdown 文字；或全部（可按类型）打包成 zip（base64）。"""
    with _lock:
        data = _load()
    if req.get("id"):
        e = next((x for x in data["entries"] if x.get("id") == req["id"]), None)
        if e is None:
            raise InputError("找不到这个条目")
        return {"name": _md_name(e).split("/")[-1], "text": markdown(e)}
    kind = req.get("kind")
    if kind is not None and (not isinstance(kind, str) or kind not in CLEANERS):
        raise InputError("条目类型不对")
    chosen = [e for e in data["entries"] if kind is None or e.get("kind") == kind]
    if not chosen:
        raise InputError("没有可导出的条目")
    buf, used = io.BytesIO(), set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        tasks = [e for e in chosen if e["kind"] == "task"]
        for e in chosen:
            if e["kind"] == "task":
                continue
            name = _md_name(e)
            while name in used:
                name = name[:-3] + "_.md"
            used.add(name)
            z.writestr(name, markdown(e))
        if tasks:
            z.writestr("待办/待办清单.md", "# 待办清单\n\n" + "".join(markdown(t) for t in tasks))
    return {"name": "研究笔记本_Markdown.zip", "base64": base64.b64encode(buf.getvalue()).decode("ascii")}


def cite_keys(papers: List[Dict[str, Any]]) -> List[str]:
    """按笔记本里文献卡片的顺序给出 BibTeX 引用键（第一作者姓 + 年份，重名加 b、c……）。
    “论文导出”和“写引言”用同一套键，保证正文里的引用和 refs.bib 对得上。"""
    out, used = [], set()
    for p in papers:
        first = re.sub(r"[^A-Za-z]", "", (p.get("author") or "anon").split(";")[0].split(",")[0].split(" ")[-1]) or "anon"
        key = f"{first.lower()}{p.get('year') or ''}"
        base, n = key, 1
        while key in used:
            n += 1
            key = f"{base}{chr(96 + n) if n <= 26 else n}"
        used.add(key)
        out.append(key)
    return out


def bibtex_entry(p: Dict[str, Any], key: str) -> str:
    # 字段会经 BibTeX 写进 .bbl、再被 LaTeX 读入：去掉花括号和反斜杠（命令），免得卡片里的文字在编译时读写文件或运行命令
    esc = lambda s: re.sub(r"\^\^+", "^", str(s).replace("{", "").replace("}", "").replace("\\", ""))
    fields = [("title", p.get("title")), ("author", (p.get("author") or "").replace("; ", " and ")),
              ("year", p.get("year")), ("journal", p.get("venue")), ("doi", p.get("doi")), ("url", p.get("url"))]
    return f"@article{{{key},\n" + ",\n".join(f"  {k} = {{{esc(v)}}}" for k, v in fields if v not in ("", None)) + "\n}\n"


def paper_cards() -> List[Dict[str, Any]]:
    """全部文献卡片（只读副本），每张带上引用键 cite_key。"""
    with _lock:
        data = _load()
    papers = [dict(e) for e in data["entries"] if e.get("kind") == "paper"]
    for p, k in zip(papers, cite_keys(papers)):
        p["cite_key"] = k
    return papers


def bibtex_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """文献卡片导出为 BibTeX（写论文时只引用库里有的文献）。"""
    with _lock:
        data = _load()
    papers = [e for e in data["entries"] if e.get("kind") == "paper"]
    if not papers:
        raise InputError("还没有文献卡片")
    out = [bibtex_entry(p, k) for p, k in zip(papers, cite_keys(papers))]
    return {"name": "研究笔记本文献.bib", "text": "\n".join(out), "count": len(papers)}


# ---------------------------------------------------------------------- 写入 Obsidian 知识库（单向）
def _obsidian_target(vault: str, sub: str) -> Path:
    root = Path(str(vault)).expanduser()
    if not root.is_absolute() or not root.is_dir():
        raise InputError("请填写已存在的 Obsidian 知识库文件夹的完整路径（例如 /Users/你的用户名/Documents/科研知识库）")
    rel = Path(sub or "SPC研究笔记本")
    if rel.is_absolute() or ".." in rel.parts or any(p.startswith(".") for p in rel.parts) or not rel.parts:
        raise InputError("子文件夹须是知识库里的普通相对路径，不能以点开头或包含 ..")
    root = root.resolve()
    target = (root / rel).resolve()
    if root not in target.parents and target != root:
        raise InputError("子文件夹不能指向知识库外面")
    return target


def root_of(target: Path) -> Path:
    return target.resolve()


def obsidian_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """把文献卡片、论文笔记、研究方案、实验记录写成 Markdown 放进知识库子文件夹。

    只覆盖本程序以前写过的同名文件（文件里有 SPC-NOTEBOOK 标记且编号相同）；你自己的同名笔记会跳过，不会被改动。
    单向写出，不读回 Obsidian 里的修改。
    """
    from . import demo
    demo.guard("obsidian", InputError)   # 在线演示、服务器多用户：不写服务器上的文件夹
    vault = _text(req, "vault", 500, "知识库路径", required=True)
    target = _obsidian_target(vault, _text(req, "folder", 120, "子文件夹"))
    with _lock:
        data = _load()
    written, unchanged, skipped = 0, 0, []
    for e in data["entries"]:
        if e.get("kind") == "task":
            continue
        f = target / _md_name(e)
        if root_of(target) not in f.resolve().parents:
            skipped.append(_md_name(e))
            continue
        text = markdown(e)
        if f.exists():
            try:
                old = f.read_text("utf-8")
            except OSError:
                old = ""
            if f"<!-- SPC-NOTEBOOK:{e['id']} -->" not in old:
                skipped.append(str(f.relative_to(target)))
                continue
            if old == text:
                unchanged += 1
                continue
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text, "utf-8")
        except OSError as err:
            raise InputError(f"写入 {f} 失败：{err}")
        written += 1
    return {"folder": str(target), "written": written, "unchanged": unchanged, "skipped": skipped[:50],
            "skipped_count": len(skipped)}


# ---------------------------------------------------------------------- 备份与恢复
def export_api(req: Dict[str, Any]) -> Dict[str, Any]:
    with _lock:
        data = _load()
    return {"name": f"研究笔记本备份_{time.strftime('%Y-%m-%d')}.json", "data": data}


def _clean_versions(vs: Any) -> List[Dict[str, Any]]:
    out = []
    for v in vs if isinstance(vs, list) else []:
        try:
            out.append({**_clean_plan(v), "version": int(v.get("version", 1)), "reason": str(v.get("reason", ""))[:500],
                        "updated": str(v.get("updated", ""))[:20]})
        except (InputError, TypeError, ValueError, AttributeError):
            continue
    return out[-MAX_VERSIONS:]


def import_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """从备份恢复。mode=merge：按编号合并（同编号用备份里的）；mode=replace：整个替换。每条都重新检查。"""
    d = req.get("data")
    mode = req.get("mode") or "merge"
    if mode not in ("merge", "replace"):
        raise InputError("恢复方式须为 merge 或 replace")
    if not isinstance(d, dict) or d.get("format") != FORMAT or not isinstance(d.get("entries"), list):
        raise InputError("这不是研究笔记本的备份文件")
    if not isinstance(d.get("version"), int) or d["version"] > VERSION:
        raise InputError("备份文件版本较新，请先更新控制台")
    if len(d["entries"]) > MAX_ENTRIES:
        raise InputError(f"备份里的条目超过 {MAX_ENTRIES} 条")
    good, bad = [], 0
    for e in d["entries"]:
        try:
            if not isinstance(e, dict) or e.get("kind") not in CLEANERS or not isinstance(e.get("id"), str) \
                    or not re.fullmatch(r"[a-z]+-[0-9a-f]+-[0-9a-f]+", e["id"]):
                raise InputError("条目格式不对")
            clean = CLEANERS[e["kind"]](e)
            item = {"id": e["id"], "kind": e["kind"], **clean,
                    "created": str(e.get("created", ""))[:20], "updated": str(e.get("updated", ""))[:20]}
            if e["kind"] == "plan":
                item.update(version=int(e.get("version", 1)) if isinstance(e.get("version"), int) else 1,
                            frozen=bool(e.get("frozen")), frozen_at=str(e.get("frozen_at", ""))[:20],
                            reason=str(e.get("reason", ""))[:500],
                            versions=_clean_versions(e.get("versions")),
                            runs=[a for a in (e.get("runs") or []) if isinstance(a, dict) and isinstance(a.get("summary"), list)][-MAX_RUN_AUDITS:])
            good.append(item)
        except (InputError, TypeError, ValueError):
            bad += 1
    with _lock:
        data = _load() if mode == "merge" else _empty()
        byid = {e["id"]: i for i, e in enumerate(data["entries"])}
        for item in good:
            if item["id"] in byid:
                data["entries"][byid[item["id"]]] = item
            else:
                data["entries"].append(item)
        if len(data["entries"]) > MAX_ENTRIES:
            raise InputError(f"合并后超过 {MAX_ENTRIES} 条；请用“整个替换”或先删掉一些")
        if isinstance(d.get("project"), dict):
            try:
                pj = d["project"]
                stages = pj.get("stages")
                if isinstance(stages, list) and len(stages) == len(STAGES):
                    data["project"] = {"name": _text(pj, "name", 120, "项目名称") or "我的科研项目",
                                       "stages": [{"name": n, "progress": max(0, min(100, int(s.get("progress", 0))))}
                                                  for n, s in zip(STAGES, stages) if isinstance(s, dict)]}
            except (InputError, TypeError, ValueError):
                pass
        _save(data)
    return {"imported": len(good), "skipped": bad, "total": len(data["entries"])}


def tasks_from_checklist_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """把“修改已有手稿 R0–R8”清单一次加入待办（论文写作阶段）。"""
    with _lock:
        data = _load()
        have = {e.get("text") for e in data["entries"] if e.get("kind") == "task"}
        added = 0
        for t in REVISION_CHECKLIST:
            if t in have:
                continue
            if len(data["entries"]) >= MAX_ENTRIES:
                break
            data["entries"].append({"id": _new_id("task"), "kind": "task", "text": t, "stage": "论文写作",
                                    "priority": "普通", "done": False, "due": "", "created": _now(), "updated": _now()})
            added += 1
        _save(data)
    return {"added": added}


ROUTES = {
    "/api/notebook/list": list_api,
    "/api/notebook/get": get_api,
    "/api/notebook/save": save_api,
    "/api/notebook/delete": delete_api,
    "/api/notebook/project": project_api,
    "/api/notebook/template": template_api,
    "/api/notebook/freeze": freeze_api,
    "/api/notebook/runs": runs_api,
    "/api/notebook/import_refs": import_refs_api,
    "/api/notebook/zotero": zotero_api,
    "/api/notebook/markdown": markdown_api,
    "/api/notebook/bibtex": bibtex_api,
    "/api/notebook/obsidian": obsidian_api,
    "/api/notebook/export": export_api,
    "/api/notebook/import": import_api,
    "/api/notebook/checklist": tasks_from_checklist_api,
}
# 这些接口的请求可能较大（长方案、文献文件、逐次记录、备份），仍只在本机传输
BIG_BODY = {"/api/notebook/save": 2 * 1024 * 1024, "/api/notebook/import_refs": 9 * 1024 * 1024,
            "/api/notebook/runs": 16 * 1024 * 1024, "/api/notebook/import": 40 * 1024 * 1024}
