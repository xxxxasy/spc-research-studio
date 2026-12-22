"""“案例应用”页的“真实数据集”：把真实数据放到用它做案例的地方，并一键跑完一个案例分析。

真实数据只在这里“列出来”，不另存一份：
  - 内置数据集（samples.BUILTINS）：仓库里自带的 NIST / NAB 实测数据。“隐藏示例”只是不在启动时自动放进数据集列表，
    这里照样列出（标“已隐藏”），点一下仍可载入；
  - 公开数据集：datasets/download.py 目录里、已经下载到这台电脑的（不是内置的）；
  - 我的真实数据：数据集列表里导入的数据（source = imported，不含内置、公开数据集和示例），以及
    “我的数据集”库里保存过、还没放回内存的导入数据。模拟、因果生成和示例数据都不算真实数据，留在“数据中心”。

一键案例分析（/api/case/run）按数据自动选：数据列、子组、控制图、第一阶段长度；画控制图（第一阶段估计控制限、
第二阶段监控），再给出诊断：第一阶段失控点、第二阶段第一次报警、和设计误报率（在控 ARL₀）的比较、自相关和过度离散的提醒、
有故障标签时的检出延迟，以及下一步去哪一页。返回里的 case_interpretation 把控制图的规则解读和这份诊断合在一起，
网页把它登记成“质量控制图”的最近结果，论文初稿页“从分析结果填入”、报告页“加入报告”和项目导出都能用到。

在控 ARL₀ 的出处（正态、参数已知、各点独立时；第一阶段估计的控制限会让实际 ARL₀ 偏离，见 Jensen et al. 2006,
JQT 38:349）：
  - 只用规则 1（3σ）：370.4；西方电气 4 条（规则 2 为 8 点）：91.75（Champ & Woodall 1987 的马尔可夫链精确值，stats/runrules.PRESET_ARL）；
  - EWMA λ = 0.2、L = 2.962：约 500（Lucas & Saccucci 1990, Technometrics 32:1, 表 3）；
  - 双侧表格 CUSUM k = 0.5、h = 4.77：约 370（Montgomery,《统计质量控制导论》第 6 版 §9.1.3）。
  EWMA / CUSUM 优先用控制图结果里按实际控制限算出的值（estimates.arl0，EWMA 为时变限），上面两个数只在没有时兜底。
  C 图按泊松(c̄) 计算：只用规则 1 时精确求和，其他规则组合用逐点模拟（poisson_c_arl0）。

    POST /api/case/datasets  {}                                    → {builtin, public, mine, library, hidden, checked}
                             每项有出处（source）、许可（license）、规模（rows、cols、size）、变量（variables）、建议的分析（suggest）
    POST /api/case/open      {kind: builtin|public|mine|library, key|name|id}
                                                                   → {dataset, datasets, plan}
    POST /api/case/run       {dataset, column?, by?, chart?, phase1?, label_col?}
                                                                   → {plan, request, result, diagnosis, arl0,
                                                                      case_interpretation, next}
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional

import numpy as np

from . import samples
from .api import InputError, _dataset, _num, bad_request
from .store import STORE

# 每份内置数据集的案例做法（没写的按数据自动选）：列、子组列、控制图、第一阶段长度（单值图为点数，子组图为子组数）
CASE_PRESETS: Dict[str, Dict[str, Any]] = {
    "nist_lithography": {"column": "linewidth", "by": "cassette", "chart": "xbar_s", "phase1": 20,
                         "zh": "按晶圆盒分子组画 X̄-S 图，前 20 盒估计控制限；对照“合理子组”的讨论。",
                         "en": "X̄-S chart with cassettes as subgroups; the first 20 cassettes estimate the limits."},
    "nist_wafer_defects": {"column": "defects", "chart": "c", "phase1": 15,
                           "zh": "每片晶圆一个检验单位画 C 图，前 15 片估计控制限，再看过度离散。",
                           "en": "c chart with one wafer per inspection unit; the first 15 wafers estimate the limits."},
    "nist_standard_resistor": {"column": "resistance", "chart": "imr", "phase1": 200,
                               "zh": "前 200 次测量估计控制限，看后面的缓慢漂移什么时候被发现。",
                               "en": "The first 200 measurements estimate the limits; when is the slow drift detected?"},
    "nist_aerosol_particle_size": {"column": "particle_size", "chart": "imr", "phase1": 150,
                                   "zh": "I-MR 图会因强自相关大量报警：这正是要讨论的问题，下一步用预测残差图。",
                                   "en": "The I-MR chart signals a lot because of strong autocorrelation; follow up with a residual chart."},
    "nist_bj_series_f": {"column": "yield", "chart": "imr", "phase1": 35,
                         "zh": "前 35 批估计控制限；负自相关让移动极差偏大、控制限偏宽。",
                         "en": "The first 35 batches estimate the limits; negative autocorrelation widens them."},
    "nist_josephson_cryothermometry": {"column": "counts", "chart": "imr",
                                       "zh": "列名叫 counts，但这是低温计的整数电压读数，不是缺陷计数：方差只有均值的约 0.0006 倍，"
                                             "远小于泊松计数应有的 1 倍，C 图的控制限会宽约 120 倍。所以画 I-MR 图；读数只取少数几个值，"
                                             "注意测量分辨率让移动极差只有几档。",
                                       "en": "The column is called counts, but these are integer voltage readings of a cryothermometer, not defect counts: "
                                             "the variance is about 0.0006 times the mean instead of about 1 for Poisson counts, so c-chart limits "
                                             "would be about 120 times too wide. An I-MR chart is used; the readings take only a few values, so the "
                                             "moving ranges come in a few steps."},
    "nab_machine_temperature": {"column": "value", "chart": "ewma", "phase1": 500, "size": 4,
                                "label_col": "in_anomaly_window",
                                "zh": "每 4 个点取均值（共 5000 个子组）画 EWMA 图，前 500 个子组（约前 2000 行，在第一个异常窗口之前）估计控制限。"
                                      "温度序列几乎完全自相关（r₁≈1），常规控制图会几乎处处报警：这正是这个案例要说明的问题，"
                                      "诊断会给出该怎么做（残差图、按标签比较检出延迟）。",
                                "en": "EWMA of means of 4 consecutive points (5000 subgroups); the first 500 subgroups (about 2000 rows, "
                                      "before the first anomaly window) estimate the limits. The series is almost perfectly autocorrelated "
                                      "(r1 about 1), so ordinary charts signal nearly everywhere; that is the point of this case."},
}

_SUB_RE = re.compile(r"subgroup|子组|^group$|批次|^batch$|cassette|^lot$|^sample$|样本号", re.I)
_COUNT_RE = re.compile(r"defect|count|缺陷|不合格|nonconform|errors?$", re.I)
_LABEL_RE = re.compile(r"fault|label|anomal|故障|标签|^y$|in_control|outlier", re.I)
_INDEX_RE = re.compile(r"^(t|id|idx|index|row|time|date|timestamp|run|run_seq|序号|时间|日期|行号)$", re.I)
MAX_POINTS = 5000      # 与 stats.control.MAX_POINTS 一致：再多就把相邻点取均值
MAX_VARS = 40          # 卡片上最多列出多少个变量名


# ====================================================================== 列出真实数据
def _loaded_ids() -> Dict[str, str]:
    return {d["name"]: d["id"] for d in reversed(STORE.list())}


def _get(ds_id: Any):
    try:
        return STORE.get(ds_id)
    except Exception:   # 刚被删掉
        return None


def _real_meta(d: Dict[str, Any]) -> bool:
    """数据集列表里的一项是不是用户自己的真实数据（导入的；不是内置、公开目录和示例本身）。"""
    meta = d.get("meta") or {}
    if d.get("source") != "imported" or meta.get("sample"):
        return False
    if meta.get("builtin") and d.get("name") in samples.EXAMPLE_NAMES:
        return False
    if meta.get("public") or str(d.get("name") or "").startswith(samples._PUBLIC_PREFIX):
        return False
    return True


def _cat_by_name() -> Dict[str, Dict[str, Any]]:
    try:
        return samples._catalog_by_name()
    except Exception:   # 目录脚本坏了也不影响列出内置数据
        return {}


def _here(t: str, lang: str = "zh") -> str:
    """samples.BUILTINS 的做法是按数据页写的（“本页的数据体检”）；在真实数据集页要说清是哪一页。"""
    if lang == "en":
        return t.replace("on this page", "on Data Center → Data")
    return t.replace("在本页“数据体检”", "在“数据中心 → 数据”页的“数据体检”").replace("本页“数据体检”", "“数据中心 → 数据”页的“数据体检”")


def _suggest_text(key: str, b: Dict[str, Any], lang: str = "zh") -> str:
    p = CASE_PRESETS.get(key)
    if p:
        return p["en" if lang == "en" else "zh"]
    steps = b.get("steps_en" if lang == "en" else "steps") or []
    return steps[0] if steps else ""


def list_real() -> Dict[str, Any]:
    ids = _loaded_ids()
    hidden = set(samples.hidden_examples())
    cat = _cat_by_name()
    builtin = []
    for b in samples.BUILTINS:
        if not (samples.DATA_DIR / b["file"]).is_file():
            continue
        c = cat.get(b["key"], {})
        info = _builtin_info(b)
        builtin.append({
            "kind": "builtin", "key": b["key"], "name": b["name"], "name_en": b["name_en"],
            "purpose": b["purpose"], "purpose_en": b["purpose_en"],
            "suggest": _suggest_text(b["key"], b), "suggest_en": _suggest_text(b["key"], b, "en"),
            "steps": [_here(t) for t in b["steps"]], "steps_en": [_here(t, "en") for t in b["steps_en"]],
            "columns": b.get("columns", []),
            "label_col": b.get("label_col"), "time_col": b.get("time_col"),
            "license": c.get("license", ""), "license_url": c.get("license_url", ""),
            "source": c.get("attribution", ""), "source_page": c.get("source_page", ""),
            "origin": "NAB" if b["key"].startswith("nab_") else "NIST",
            "rows": info["rows"], "cols": len(info["variables"]), "variables": info["variables"],
            "size": c.get("approx_size", ""), "hidden": b["name"] in hidden,
            "loaded": b["name"] in ids, "id": ids.get(b["name"]),
        })
    public = []
    for name, d in cat.items():
        if name in samples.BUILTIN_BY_KEY:
            continue
        try:
            files = samples._local_files(name)
        except Exception:
            files = []
        if not files:
            continue
        label = f"{samples._PUBLIC_PREFIX}{name}"
        loaded = [n for n in ids if n.startswith(label)]
        ds0 = _get(ids[loaded[0]]) if loaded else None
        public.append({
            "kind": "public", "key": name, "name": d.get("title_zh") or d.get("title") or name, "name_en": d.get("title") or name,
            "purpose": d.get("use_zh", ""), "purpose_en": d.get("use", "") or d.get("title", ""),
            "suggest": "载入后用“一键案例分析”自动选列和控制图；数据是否受控先看第一阶段。",
            "suggest_en": "Load it and run the one-click case study; check Phase I first.",
            "license": d.get("license", ""), "license_url": d.get("license_url", ""),
            "source": d.get("attribution", ""), "source_page": d.get("source_page", ""), "origin": d.get("kind", "") or "public",
            "files": [p.name for p in files], "size": d.get("approx_size", ""),
            "rows": ds0.rows if ds0 is not None else 0, "cols": len(ds0.columns) if ds0 is not None else 0,
            "variables": list(ds0.columns)[:MAX_VARS] if ds0 is not None else [],
            "loaded": bool(loaded), "id": ids.get(loaded[0]) if loaded else None,
        })
    mine = []
    in_store_lib = set()
    for d in STORE.list():
        if not _real_meta(d):
            continue
        meta = d.get("meta") or {}
        if meta.get("library_id"):
            in_store_lib.add(meta["library_id"])
        note = str(meta.get("note") or "")
        ds0 = _get(d["id"])
        mine.append({
            "kind": "mine", "id": d["id"], "name": d["name"], "rows": d["rows"], "cols": d["cols"],
            "purpose": f"导入的文件 {meta.get('file')}" if meta.get("file") else ("来自项目文件" if meta.get("from_project") else "导入的数据"),
            "purpose_en": f"Imported file {meta.get('file')}" if meta.get("file") else "Imported data",
            "note": note[:300], "source": str(meta.get("source") or ""), "license": str(meta.get("license") or ""),
            "variables": list(ds0.columns)[:MAX_VARS] if ds0 is not None else [],
            "suggest": "一键案例分析会按列名和数值类型选控制图；也可以自己改列、子组和第一阶段长度。",
            "suggest_en": "The one-click case study picks the chart from column names and value types; you can change it.",
            "loaded": True, "origin": "mine",
        })
    library = []
    try:
        from . import library as lib
        for m in lib.list_api({}).get("items", []):
            if m.get("source") != "imported" or m["id"] in in_store_lib:
                continue
            meta = m.get("meta") or {}
            if meta.get("sample") or meta.get("public") or (meta.get("builtin") and m.get("name") in samples.EXAMPLE_NAMES):
                continue
            library.append({
                "kind": "library", "id": m["id"], "name": m.get("name", ""), "rows": m.get("rows", 0), "cols": m.get("cols", 0),
                "purpose": m.get("note") or "“我的数据集”库里保存的导入数据", "purpose_en": m.get("note") or "Imported data saved in My datasets",
                "suggest": "放回数据集列表后做一键案例分析。", "suggest_en": "Load it back, then run the one-click case study.",
                "tags": m.get("tags") or [], "variables": [str(c.get("name") if isinstance(c, dict) else c) for c in (m.get("columns") or [])][:MAX_VARS],
                "loaded": False, "origin": "library",
            })
    except Exception:   # 库读不了不影响其他几类
        library = []
    return {"builtin": builtin, "public": public, "mine": mine, "library": library,
            "hidden": sorted(n for n in hidden if n in {b["name"] for b in samples.BUILTINS}),
            "checked": _catalog_checked()}


def _catalog_checked() -> str:
    try:
        return str(samples._catalog_data().get("checked") or "")
    except Exception:
        return ""


_INFO_CACHE: Dict[str, Any] = {}


def _builtin_info(b: Dict[str, Any]) -> Dict[str, Any]:
    """内置数据文件的行数和变量名（只读表头、数行数，不解析数值；按文件修改时间缓存）。"""
    f = samples.DATA_DIR / b["file"]
    try:
        key = f"{f}:{f.stat().st_mtime_ns}"
    except OSError:
        return {"rows": 0, "variables": []}
    if key in _INFO_CACHE:
        return _INFO_CACHE[key]
    try:
        raw = f.read_bytes().decode("utf-8-sig", errors="replace")
        lines = [ln for ln in raw.splitlines() if ln.strip()]
        head = [c.strip().strip('"') for c in lines[0].split(",")] if lines else []
        rows = max(len(lines) - 1, 0)
    except OSError:
        head, rows = [], 0
    if b["key"] == "nab_machine_temperature":   # 与 samples._builtin_columns 一致：前 NAB_ROWS 行，加 t 和标签列
        head = ["t"] + head + ["in_anomaly_window"]
        rows = min(rows, samples.NAB_ROWS)
    out = {"rows": rows, "variables": head[:MAX_VARS]}
    _INFO_CACHE[key] = out
    return out


def datasets_api(req: Dict[str, Any] = None) -> Dict[str, Any]:
    return list_real()


# ====================================================================== 打开（放进数据集列表）
def _builtin_key_of(ds) -> Optional[str]:
    k = (ds.meta or {}).get("builtin")
    return k if isinstance(k, str) and k in samples.BUILTIN_BY_KEY and ds.name == samples.BUILTIN_BY_KEY[k]["name"] else None


def open_api(req: Dict[str, Any]) -> Dict[str, Any]:
    req = req or {}
    kind = req.get("kind")
    if kind == "builtin":
        key = str(req.get("key") or "")
        b = samples.BUILTIN_BY_KEY.get(key)
        if b is None:
            raise InputError("没有这份内置数据集")
        samples.load_builtin(key)
        ds_id = _loaded_ids().get(b["name"])
    elif kind == "public":
        name = str(req.get("key") or req.get("name") or "")
        r = samples.load_public_api({"name": name})
        ids = _loaded_ids()
        label = f"{samples._PUBLIC_PREFIX}{name}"
        hit = [n for n in ids if n.startswith(label)]
        ds_id = ids.get(hit[0]) if hit else None
        if r.get("added") and not ds_id:
            ds_id = ids.get(r["added"][0])
    elif kind == "library":
        from . import library as lib
        ds_id = lib.load_api({"id": req.get("id")})["dataset"]["id"]
    elif kind == "mine":
        ds_id = _dataset({"dataset": req.get("id")}).id
    else:
        raise bad_request("案例数据的来源")
    if not ds_id:
        raise InputError("没能放进数据集列表")
    ds = _dataset({"dataset": ds_id})
    return {"dataset": ds.info(), "datasets": STORE.list(), "plan": plan_case(ds)}


# ====================================================================== 自动选择
def _numeric_cols(ds) -> List[str]:
    return [c for c in ds.columns if ds.is_numeric(c)]


def _is_index_like(ds, c: str) -> bool:
    if _INDEX_RE.match(c):
        return True
    x = ds.numeric(c)
    x = x[np.isfinite(x)]
    if x.size >= 3 and np.all(np.diff(x) > 0) and np.allclose(x, np.round(x)):
        d = np.diff(x)
        return bool(np.allclose(d, d[0]))     # 等间隔的行号 / 时间戳
    return False


def _label_col(ds, hint: Any = None) -> Optional[str]:
    if isinstance(hint, str) and hint in ds.columns:
        return hint
    for c in ds.columns:
        if _LABEL_RE.search(c) and ds.is_numeric(c):
            v = ds.numeric(c)
            v = v[np.isfinite(v)]
            if v.size and set(np.unique(v).tolist()) <= {0.0, 1.0}:
                return c
    return None


def _sub_col(ds, column: str) -> Optional[str]:
    for c in ds.columns:
        if c == column or not _SUB_RE.search(c):
            continue
        vals = ds.text(c)
        k = len(set(vals))
        if 8 <= k < len(vals) and len(vals) / k >= 2:
            return c
    return None


def _default_phase1(n: int) -> int:
    """单值数据的缺省第一阶段点数。估计参数的单值图要让实际误报率接近名义值，通常需要上百个点
    （Quesenberry 1993, JQT 25:237；Jensen et al. 2006, JQT 38:349），所以数据够时至少取 100 点，
    但至少留一半给第二阶段监控；数据多时仍取前三分之一（最多 1000 点）。"""
    if n < 30:
        return max(2, n // 2)
    return int(min(max(20, n // 3, min(100, n // 2)), 1000))


def plan_case(ds, req: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """按数据（和内置数据集的案例做法）给出一套设置；req 里给了的项优先。"""
    req = req or {}
    reasons_zh: List[str] = []
    reasons_en: List[str] = []
    key = _builtin_key_of(ds)
    preset = dict(CASE_PRESETS.get(key, {})) if key else {}
    b = samples.BUILTIN_BY_KEY.get(key) if key else None
    nums = _numeric_cols(ds)
    if not nums:
        raise InputError("这份数据没有数值列，做不了控制图")
    column = req.get("column") or preset.get("column")
    if not column and b and b.get("columns"):
        column = b["columns"][0]
    label = _label_col(ds, req.get("label_col") or preset.get("label_col") or (b or {}).get("label_col"))
    if not column or column not in ds.columns or not ds.is_numeric(column):
        cand = ([c for c in nums if c != label and not _is_index_like(ds, c) and not _SUB_RE.search(c)]
                or [c for c in nums if c != label and not _is_index_like(ds, c)] or [c for c in nums if c != label] or nums)
        column = cand[0]
        reasons_zh.append(f"数据列选了第一个不像行号、时间、子组编号或标签的数值列 {column}。")
        reasons_en.append(f"Column {column}: the first numeric column that is not an index, time, subgroup id or label.")
    x = ds.numeric(column)
    finite = x[np.isfinite(x)]
    if finite.size < 4:
        raise InputError(f"列「{column}」的有效数值太少")
    by = req.get("by") if "by" in req else preset.get("by")
    if by not in (None, "") and not isinstance(by, str):
        raise InputError("分组列须从列表里选", field="by")
    chart = req.get("chart") or preset.get("chart")
    size = preset.get("size")
    from . import health
    disc = health.discreteness(finite)
    if not chart:
        by = by or _sub_col(ds, column)
        if by:
            k = len(set(ds.text(by)))
            per = ds.rows / max(k, 1)
            chart = "xbar_r" if per <= 9 else "xbar_s"
            reasons_zh.append(f"列 {by} 像子组编号（{k} 组，每组约 {per:.0f} 个），用 {'X̄-R' if chart == 'xbar_r' else 'X̄-S'} 图。")
            reasons_en.append(f"Column {by} looks like a subgroup id ({k} groups of about {per:.0f}); {'X̄-R' if chart == 'xbar_r' else 'X̄-S'} chart.")
        elif disc.get("kind") == "count" and (_COUNT_RE.search(column) or disc.get("distinct", 99) <= 40) \
                and (disc.get("dispersion") is None or disc["dispersion"] >= UNDER_DISPERSION):
            chart = "c"
            reasons_zh.append(f"{column} 是非负整数（计数），用 C 图（每行一个检验单位）。")
            reasons_en.append(f"{column} holds non-negative integers (counts); c chart, one inspection unit per row.")
        elif disc.get("kind") == "count" and (_COUNT_RE.search(column) or disc.get("distinct", 99) <= 40):
            chart = "imr"
            vm = disc["dispersion"]
            reasons_zh.append(f"{column} 是非负整数，但方差只有均值的 {vm:.2g} 倍（泊松计数应约为 1 倍）：更像整数化的测量读数，"
                              "不是缺陷计数，C 图的控制限会过宽，改用 I-MR 图。")
            reasons_en.append(f"{column} holds non-negative integers, but its variance is only {vm:.2g} times its mean (about 1 for Poisson counts): "
                              "these look like rounded measurements rather than defect counts, so c-chart limits would be far too wide; I-MR chart.")
        else:
            chart = "imr"
            reasons_zh.append("每行一个观测值，用 I-MR 图（单值-移动极差）。")
            reasons_en.append("One observation per row: I-MR chart.")
    subgrouped = chart in ("xbar_r", "xbar_s") or bool(size)
    if chart in ("xbar_r", "xbar_s") and not by and not size:
        raise InputError("X̄ 图需要子组列")
    if not size and chart in ("imr", "ewma", "cusum", "ma") and ds.rows > MAX_POINTS:
        size = int(math.ceil(ds.rows / MAX_POINTS))
        if chart == "imr":
            chart = "ewma"
        reasons_zh.append(f"有 {ds.rows} 行，超过一张控制图能画的 {MAX_POINTS} 个点：每 {size} 个相邻点取均值，用 EWMA 图。")
        reasons_en.append(f"{ds.rows} rows exceed the {MAX_POINTS}-point limit: means of {size} consecutive points on an EWMA chart.")
    n_units = (len(set(ds.text(by))) if by else int(math.ceil(ds.rows / size)) if size else ds.rows)
    unit_zh = "个子组" if subgrouped else "个点"
    label_zh = "第一阶段子组数" if subgrouped else "第一阶段点数"
    user_p1 = req.get("phase1")
    if user_p1 not in (None, ""):
        # 用户填了：不合法就拒绝并说明有效范围，不再悄悄换成默认值（以前 25 点的数据填 100 会变成 12）
        try:
            phase1 = int(user_p1)
            if isinstance(user_p1, bool) or float(user_p1) != phase1:
                raise ValueError
        except (TypeError, ValueError):
            raise InputError(f"{label_zh}须为整数", field="phase1") from None
        # 有效范围和质量控制图页一样：2 到全部（等于全部时没有第二阶段，结果里会明确写出）
        if n_units < 2:
            raise InputError(f"数据只有 {n_units} {unit_zh}，不够估计控制限", field="phase1")
        if not 2 <= phase1 <= n_units:
            raise InputError(f"{label_zh}须在 2–{n_units} 之间（本数据共 {n_units} {unit_zh}；填 {n_units} 表示全部用来估计控制限，"
                             f"没有第二阶段（监控段）；要留监控段请填 {n_units - 1} 以下）", field="phase1")
        if phase1 == n_units:
            reasons_zh.append(f"第一阶段用了全部 {n_units} {unit_zh}估计控制限：没有第二阶段（监控段），只做回顾性分析。")
            reasons_en.append(f"Phase I uses all {n_units} {'subgroups' if subgrouped else 'points'}: there is no Phase II (monitoring) segment, only a retrospective analysis.")
    else:
        default = _default_phase1(n_units) if not subgrouped else int(min(max(10, n_units * 2 // 3), 50, n_units - 1))
        phase1 = preset.get("phase1")
        if phase1 not in (None, "", 0) and not 2 <= int(phase1) < n_units:
            reasons_zh.append(f"案例预设的第一阶段 {int(phase1)} {unit_zh}超出这份数据的范围（共 {n_units} {unit_zh}），已改用 {default}。")
            reasons_en.append(f"The preset Phase I size {int(phase1)} exceeds these data ({n_units}); {default} is used instead.")
            phase1 = None
        if phase1 in (None, "", 0):
            phase1 = max(2, min(n_units - 1, default))
            reasons_zh.append(f"第一阶段用前 {phase1} {unit_zh}估计控制限，后面 {n_units - phase1} {unit_zh}是第二阶段（监控）。")
            reasons_en.append(f"Phase I: the first {phase1} {'subgroups' if subgrouped else 'points'} estimate the limits; the remaining {n_units - phase1} are Phase II.")
    phase1 = int(phase1)
    plan = {"column": column, "chart": chart, "by": by or None, "size": size, "phase1": phase1, "label_col": label,
            "units": n_units, "subgrouped": subgrouped, "builtin": key, "dataset": ds.id, "dataset_name": ds.name,
            "reasons": reasons_zh, "reasons_en": reasons_en,
            "preset": preset.get("zh", ""), "preset_en": preset.get("en", "")}
    return plan


# ====================================================================== 一键案例分析
def _chart_req(ds, plan: Dict[str, Any]) -> Dict[str, Any]:
    r: Dict[str, Any] = {"dataset": ds.id, "chart": plan["chart"], "column": plan["column"], "rules": "we",
                         "limits_from": "estimate", "phase1": plan["phase1"]}
    if plan["chart"] in ("xbar_r", "xbar_s"):
        r["by"] = plan["by"]
        r["method"] = "auto"
    if plan.get("size"):
        r["size"] = plan["size"]
        r["partial"] = "drop"
    if plan["chart"] == "ewma":
        r.update(lam=0.2, L=2.962)
    if plan["chart"] == "cusum":
        r.update(k=0.5, h=4.77)
    return r


# 时间加权图在默认设置下的在控 ARL₀（出处见模块说明）
EWMA_ARL0 = 500.0
CUSUM_ARL0 = 370.0
# 计数数据的方差 / 均值（泊松时约为 1）：低于 UNDER_DISPERSION 时不按计数画 C 图；诊断里低于它或高于 OVER_DISPERSION 时提示
UNDER_DISPERSION = 0.5
OVER_DISPERSION = 1.5
_POIS_CACHE: Dict[Any, Dict[str, Any]] = {}


def _pois_sf_cdf(lam: float, hi: float, lo: float) -> float:
    """泊松(λ) 落在 (lo, hi) 之外（严格大于 hi 或严格小于 lo）的概率，对数空间逐项求和。"""
    top = int(math.floor(hi)) + 1
    js = np.arange(0, max(top, 1))
    logp = js * math.log(lam) - lam - np.array([math.lgamma(j + 1) for j in js])
    inside = np.exp(logp)[(js >= lo - 1e-12) & (js <= hi + 1e-12)].sum()
    return float(max(0.0, 1.0 - inside))


def poisson_c_arl0(cbar: float, tests: List[int], params: Optional[Dict[int, Dict[str, float]]] = None) -> Dict[str, Any]:
    """C 图（控制限 c̄ ± kσ，σ = √c̄，下限截到 0）在泊松(c̄) 在控数据上的 ARL₀。只有规则 1 时精确求和，
    其他规则组合用与判异完全相同的逐点模拟（2 万次，标准化值取 (X − c̄)/√c̄）。"""
    from ..stats import runrules as RR
    P = params or RR.normalize_params(None)
    tests = sorted({int(t) for t in tests})
    key = (round(float(cbar), 9), tuple(tests), repr(sorted((t, sorted(P[t].items())) for t in tests)))
    if key in _POIS_CACHE:
        return dict(_POIS_CACHE[key])
    k = float(P[1]["k"])
    sd = math.sqrt(cbar)
    if tests == [1]:
        pr = _pois_sf_cdf(cbar, cbar + k * sd, max(0.0, cbar - k * sd))
        out = {"arl": 1.0 / pr if pr > 0 else float("inf"), "se": 0.0, "method": "exact"}
    else:
        out = RR.simulate_arl(tests, P, reps=20000, seed=20261222,
                              sampler=lambda rng, n: (rng.poisson(cbar, n) - cbar) / sd)
    _POIS_CACHE[key] = dict(out)
    while len(_POIS_CACHE) > 100:
        _POIS_CACHE.pop(next(iter(_POIS_CACHE)))
    return out


def design_arl0(plan: Dict[str, Any], res: Dict[str, Any]) -> Dict[str, Any]:
    """这张图（所选判异规则）在在控、参数已知、各点独立时的 ARL₀ 和出处（计量图按正态，C 图按泊松）。"""
    est = res.get("estimates") if isinstance(res.get("estimates"), dict) else {}
    ea = est.get("arl0")
    if plan["chart"] in ("ewma", "cusum") and isinstance(ea, (int, float)) and ea > 0:
        return {"arl": float(ea), "source": "chart"}        # 图上按实际控制限算出的值（EWMA 为时变限）
    a = res.get("arl0")
    if isinstance(a, dict) and isinstance(a.get("arl"), (int, float)) and a["arl"] > 0:
        return {"arl": float(a["arl"]), "source": "chart"}
    if plan["chart"] == "ewma":
        return {"arl": EWMA_ARL0, "source": "Lucas & Saccucci (1990)"}
    if plan["chart"] == "cusum":
        return {"arl": CUSUM_ARL0, "source": "Montgomery (2009) §9.1.3"}
    from ..stats import runrules as RR
    p0 = (res.get("panels") or [{}])[0]
    rules = res.get("rules") if isinstance(res.get("rules"), dict) else {}
    tests = p0.get("tests") or rules.get("tests") or RR.PRESETS["we"]
    if plan["chart"] == "c" and isinstance(est.get("center"), (int, float)) and est["center"] > 0:
        try:
            pn = rules.get("name") if rules.get("name") in RR.PRESETS else (res.get("rules_set") or "we")
            P = RR.normalize_params(rules.get("params") or None, tests, preset=pn if pn in RR.PRESETS else None)
            a = poisson_c_arl0(float(est["center"]), list(tests), P)
            return {"arl": float(a["arl"]), "source": "poisson", "method": a.get("method"), "se": a.get("se")}
        except Exception:   # 退回正态近似
            pass
    try:
        a = RR.in_control_arl(tests, rules.get("params") or {})
        arl = float(a["arl"])
    except Exception:   # 规则组合算不出时按西方电气 4 条
        arl = float(RR.PRESET_ARL["we"]["arl"])
    # 计数型图的点不是正态的，这个 ARL₀ 只是正态近似
    return {"arl": arl, "source": "normal approximation" if plan["chart"] == "c" else "runrules"}


RULE1_ARL0 = 370.4   # 只用规则 1（3σ）时的在控 ARL₀（正态、参数已知、各点独立）


def _pois_tail(lam: float, k: int) -> float:
    """泊松(lam) 下 P(X ≥ k)。"""
    if k <= 0:
        return 1.0
    term, cdf = math.exp(-lam), 0.0
    for j in range(k):
        cdf += term
        term *= lam / (j + 1)
    return max(0.0, 1.0 - cdf)


def rule_mix(plan: Dict[str, Any], res: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """计量型 Shewhart 图（I-MR、X̄-R、X̄-S）用了不止规则 1 时，把报警分成“规则 1（3σ）”和“灵敏化规则”两类，
    并判断：只看规则 1 的第二阶段报警，与受控时的预期是否相容（泊松尾概率 ≥ 1%）。
    规则越多，合在一起的在控 ARL₀ 越小、误报越多（西方电气 4 条约 92，只用规则 1 时 370）；
    报警主要来自灵敏化规则时，一键分析的结论要说清楚，不直接写“过程失控”。"""
    if plan.get("chart") not in ("imr", "xbar_r", "xbar_s"):
        return None
    panels = res.get("panels") or []
    tests = list((panels[0] if panels else {}).get("tests") or [])
    if not tests or tests == [1]:
        return None
    arl0 = design_arl0(plan, res)["arl"]
    m = int(plan["phase1"])
    r1 = {1: set(), 2: set()}         # 阶段 → 触发规则 1 的点（任何一张分图）
    other = {1: set(), 2: set()}      # 只触发灵敏化规则的点
    for p in panels:
        for f in p.get("flagged") or []:
            ph = 1 if f["i"] < m else 2
            (r1 if 1 in (f.get("tests") or []) else other)[ph].add(int(f["i"]))
    for ph in (1, 2):
        other[ph] -= r1[ph]
    n_pts = len((panels[0] if panels else {}).get("x") or [])
    n2 = max(n_pts - m, 0)
    lam = n2 * max(1, len(panels)) / RULE1_ARL0   # 受控时第二阶段规则 1 的预期误报（各分图相加，偏保守）
    k2 = len(r1[2])
    compatible = _pois_tail(lam, k2) >= 0.01
    lab = {int(f["i"]): f.get("label") for p in panels for f in p.get("flagged") or []}
    return {"tests": tests, "arl0": arl0, "n2": n2, "rule1": {ph: sorted(v) for ph, v in r1.items()},
            "other": {ph: sorted(v) for ph, v in other.items()}, "expected_rule1": lam, "rule1_compatible": compatible,
            "many_rules": arl0 < 0.5 * RULE1_ARL0, "labels": lab,
            "dominated": arl0 < 0.5 * RULE1_ARL0 and compatible and len(other[2]) > 0}


def _labels(idx: List[int], lab: Dict[int, Any], k: int = 6) -> str:
    out = "、".join(str(lab.get(i, i + 1)) for i in idx[:k])
    return out + (f" 等 {len(idx)} 个" if len(idx) > k else "")


def _units_of_rows(plan: Dict[str, Any], ds) -> List[List[int]]:
    """每个图上点对应的数据行（下标从 0 起）。"""
    if plan.get("by"):
        labels = ds.text(plan["by"])
        order: Dict[str, List[int]] = {}
        for i, v in enumerate(labels):
            order.setdefault(v, []).append(i)
        return list(order.values())
    s = int(plan.get("size") or 1)
    n = ds.rows // s if s > 1 else ds.rows
    return [list(range(i * s, (i + 1) * s)) for i in range(n)]


def diagnose(ds, plan: Dict[str, Any], res: Dict[str, Any]) -> Dict[str, List[str]]:
    zh: List[str] = []
    en: List[str] = []
    p0 = (res.get("panels") or [{}])[0]
    flagged = p0.get("flagged") or []
    xs = p0.get("x") or []
    m = plan["phase1"]
    n_pts = len(xs)
    unit_zh, unit_en = ("子组", "subgroups") if plan["subgrouped"] else ("点", "points")
    ph1 = [f for f in flagged if f["i"] < m]
    ph2 = [f for f in flagged if f["i"] >= m]
    if ph1:
        zh.append(f"第一阶段：前 {m} 个{unit_zh}里有 {len(ph1)} 个触发判异规则（第一个是图上的第 {ph1[0]['label']} 个{unit_zh}）。"
                  "先查这些点有没有可查明的原因；有的话剔除后重估控制限（在质量控制图页点图上的点剔除，或点“剔除失控点后重算”）。")
        en.append(f"Phase I: {len(ph1)} of the first {m} {unit_en} trigger a rule (first: {unit_en[:-1]} {ph1[0]['label']}). "
                  "Check them for assignable causes and re-estimate the limits without them.")
        if len(ph1) > m / 2:
            zh.append("第一阶段一半以上的点都报警：这段数据本身不是稳定的基准，控制限没有意义。先弄清原因（自相关、子组划分、过程本身在变），"
                      "不要直接拿这组控制限去监控。")
            en.append("More than half of Phase I signals: it is not a stable reference, so these limits mean little. "
                      "Find out why (autocorrelation, subgrouping, a drifting process) before monitoring with them.")
    else:
        zh.append(f"第一阶段：前 {m} 个{unit_zh}没有触发判异规则，可以作为基准估计控制限。")
        en.append(f"Phase I: none of the first {m} {unit_en} triggers a rule; they can serve as the reference.")
    n2 = max(n_pts - m, 0)
    da = design_arl0(plan, res)
    arl0 = da["arl"]
    approx = da["source"] == "normal approximation"
    pois = da["source"] == "poisson"
    a0 = f"{arl0:.0f}" + ("（计数数据只是正态近似）" if approx else "（按泊松分布算）" if pois else "")
    a0e = f"{arl0:.0f}" + (" (a normal approximation for counts)" if approx else " (computed for Poisson counts)" if pois else "")
    cond = "泊松、独立、参数已知" if pois else "正态、独立、参数已知"
    cond_en = "Poisson, independent, known parameters" if pois else "normal, independent, known parameters"
    mix = rule_mix(plan, res)
    dom = bool(mix and mix["dominated"])
    if n2:
        expected = n2 / arl0
        if ph2 and dom and len(ph2) > 3 * max(expected, 1):
            zh.append(f"第二阶段：{n2} 个{unit_zh}里有 {len(ph2)} 个报警，第一次在第 {ph2[0]['label']} 个{unit_zh}。"
                      f"过程受控时（{cond}）按这张图的在控 ARL₀≈{a0} 预计约 {expected:.2g} 次误报；报警点数比这多，"
                      "但多数是灵敏化规则对同一小段的连续报警（例如连续同侧的每一个点都算一次），见下一条。")
            en.append(f"Phase II: {len(ph2)} of {n2} {unit_en} signal, first at {ph2[0]['label']}. With ARL₀≈{a0e} for the chosen rules ({cond_en}) about "
                      f"{expected:.2g} false alarms are expected; there are more signalling points, but most are the sensitizing rules "
                      "flagging every point of one short stretch (such as a run on one side); see the next finding.")
        elif ph2:
            zh.append(f"第二阶段：{n2} 个{unit_zh}里有 {len(ph2)} 个报警，第一次在第 {ph2[0]['label']} 个{unit_zh}。"
                      f"过程受控时（{cond}）按这张图的在控 ARL₀≈{a0} 只该有约 {expected:.2g} 次误报"
                      + ("；报警明显偏多，说明过程变了，或控制限的前提（独立、正态、合理子组）不成立。" if len(ph2) > 3 * max(expected, 1) else "。"))
            en.append(f"Phase II: {len(ph2)} of {n2} {unit_en} signal, first at {ph2[0]['label']}. With ARL₀≈{a0e} for the chosen rules ({cond_en}) about "
                      f"{expected:.2g} false alarms are expected" + ("; far more signals mean the process changed or the chart's "
                      "assumptions (independence, normality, rational subgroups) fail." if len(ph2) > 3 * max(expected, 1) else "."))
        else:
            zh.append(f"第二阶段：{n2} 个{unit_zh}都没有报警（受控时按 ARL₀≈{a0} 预计约 {expected:.2g} 次误报）。")
            en.append(f"Phase II: no signal in {n2} {unit_en} (about {expected:.2g} false alarms expected at ARL₀≈{a0e}).")
    else:
        zh.append(f"没有第二阶段：第一阶段用了全部 {n_pts} 个{unit_zh}，这张图只是回顾性分析，没有用这组控制限监控新数据。")
        en.append(f"No Phase II: Phase I uses all {n_pts} {unit_en}, so this is a retrospective analysis only; the limits were not used to monitor new data.")
    if mix and mix["many_rules"]:
        ts = "、".join(str(t) for t in mix["tests"])
        ts_en = ", ".join(str(t) for t in mix["tests"])
        k1, ko = len(mix["rule1"][2]), len(mix["other"][2])
        zh.append(f"判异规则：这张图同时用了规则 {ts}，合在一起的在控 ARL₀≈{a0}（只用规则 1 即 3σ 时约 370）："
                  f"规则越多越灵敏，但误报也越多。第二阶段的报警里，触发规则 1（超出 3σ）的有 {k1} 个{unit_zh}"
                  + (f"（第 {_labels(mix['rule1'][2], mix['labels'])} 个）" if k1 else "")
                  + f"，只触发灵敏化规则（连续同侧、2σ / 1σ 区域）的有 {ko} 个；只看规则 1，受控时预计约 {mix['expected_rule1']:.2g} 次。")
        en.append(f"Rules: the chart uses rules {ts_en} together, giving an in-control ARL₀ ≈ {a0e} (about 370 with rule 1, the 3σ limit, alone): "
                  f"more rules are more sensitive but give more false alarms. In Phase II, {k1} {unit_en} trigger rule 1 (beyond 3σ) and "
                  f"{ko} trigger only the sensitizing rules (runs, 2σ / 1σ zones); with rule 1 alone about {mix['expected_rule1']:.2g} would be expected in control.")
        if dom:
            zh.append("这些报警主要来自灵敏化规则，只看 3σ 规则时报警次数与受控过程的预期相容：单凭这些报警不能断定过程失控。"
                      "值得查看的是灵敏化规则指出的那几段（例如连续同侧的一段）；如果更在意少误报，可在质量控制图页把判异规则改为只用规则 1。")
            en.append("These signals come mainly from the sensitizing rules; counting rule 1 (3σ) alone, the number of signals is consistent with an "
                      "in-control process, so these signals alone do not show that the process is out of control. Look at the stretches the "
                      "sensitizing rules point to (such as a run on one side); if fewer false alarms matter more, use rule 1 only on Control charts.")
    x = ds.numeric(plan["column"])
    x = x[np.isfinite(x)]
    from . import health
    if x.size > 10 and not plan.get("by"):
        r1 = float(health.acf(x, 1)[-1])
        if abs(r1) >= 0.5:
            zh.append(f"一阶自相关 r₁ = {r1:.2f}：数据明显不独立，{'正' if r1 > 0 else '负'}自相关会让控制限{'偏窄、误报偏多' if r1 > 0 else '偏宽、反应变慢'}。"
                      "建议在“预测”页拟合 ARIMA 后对残差做控制图，或用 EWMA 并按自相关调整控制限。")
            en.append(f"Lag-1 autocorrelation r₁ = {r1:.2f}: the data are not independent; {'positive' if r1 > 0 else 'negative'} autocorrelation makes the limits "
                      f"{'too narrow (more false alarms)' if r1 > 0 else 'too wide (slower detection)'}. Fit ARIMA on Forecast and chart the residuals.")
    if plan["chart"] == "c":
        # 统一口径：第一阶段（估计控制限用的那段）的样本方差 / 均值；泊松时约为 1
        x1 = ds.numeric(plan["column"])[:m]
        x1 = x1[np.isfinite(x1)]
        vm = float(x1.var(ddof=1) / x1.mean()) if x1.size > 1 and x1.mean() > 0 else None
        sz = res["estimates"].get("dispersion") if isinstance(res.get("estimates"), dict) else None
        szt = f"；控制图结果里的离散比（Laney 法，按移动极差估计，≈1 正常）= {sz:.2f}" if isinstance(sz, (int, float)) else ""
        szte = f"; the chart's dispersion ratio (Laney, from moving ranges, about 1 is normal) = {sz:.2f}" if isinstance(sz, (int, float)) else ""
        if vm is not None and vm > OVER_DISPERSION:
            zh.append(f"第一阶段方差 / 均值 = {vm:.2f}，明显大于泊松应有的 1（过度离散）{szt}：C 图会误报偏多，可以改用 Laney U′ 图。")
            en.append(f"Phase I variance / mean = {vm:.2f}, well above 1 for Poisson counts (over-dispersion){szte}: the c chart over-signals; consider a Laney U′ chart.")
        elif vm is not None and vm < UNDER_DISPERSION:
            zh.append(f"第一阶段方差 / 均值 = {vm:.2g}，远小于泊松应有的 1（欠离散）{szt}：这多半不是缺陷计数而是测量读数，"
                      "C 图控制限会过宽、几乎不会因单点报警；建议改用 I-MR 图（或 Laney U′ 图）。")
            en.append(f"Phase I variance / mean = {vm:.2g}, far below 1 for Poisson counts (under-dispersion){szte}: these are probably "
                      "measurements rather than defect counts, and c-chart limits are far too wide; use an I-MR chart (or Laney U′).")
        elif vm is not None:
            zh.append(f"第一阶段方差 / 均值 = {vm:.2f}（泊松应约为 1）{szt}：泊松假设大致成立。")
            en.append(f"Phase I variance / mean = {vm:.2f} (about 1 for Poisson){szte}: the Poisson assumption looks reasonable.")
        xa = ds.numeric(plan["column"])
        xa = xa[np.isfinite(xa)]
        va = float(xa.var(ddof=1) / xa.mean()) if xa.size > 1 and xa.mean() > 0 else None
        if vm is not None and vm <= OVER_DISPERSION and va is not None and va > OVER_DISPERSION and xa.size > x1.size:
            zh.append(f"不过全部 {xa.size} 个点的方差 / 均值 = {va:.2f}：第二阶段的波动比第一阶段大，可能出现了过度离散，"
                      "或过程在第二阶段变了；若长期都如此，可改用 Laney U′ 图。")
            en.append(f"All {xa.size} points give variance / mean = {va:.2f}: Phase II varies more than Phase I, which may be "
                      "over-dispersion or a change in Phase II; if it persists, consider a Laney U′ chart.")
    lab = plan.get("label_col")
    if lab and lab in ds.columns:
        y = ds.numeric(lab)
        units = _units_of_rows(plan, ds)
        bad = [i for i, rows in enumerate(units) if any(math.isfinite(y[r]) and y[r] == 1 for r in rows)]
        bad2 = [i for i in bad if i >= m]
        sig = sorted(f["i"] for f in ph2)
        if bad2 and n2 and len(ph2) > n2 / 2:
            zh.append(f"故障标签 {lab}：第二阶段一半以上的{unit_zh}都报警，这时“检出延迟”没有意义（几乎每个点都报警）。"
                      "先处理自相关或换图，再到“多图对比”页按标签比较检出延迟和误报。")
            en.append(f"Label {lab}: more than half of Phase II signals, so a detection delay means nothing here. "
                      "Deal with autocorrelation or change the chart, then compare delays on Chart comparison.")
        elif bad2:
            start = bad2[0]
            after = [i for i in sig if i >= start]
            before = [i for i in sig if i < start]
            if after:
                zh.append(f"故障标签 {lab}：第二阶段第一个故障{unit_zh}是第 {start + 1} 个，第一次报警在其后 {after[0] - start} 个{unit_zh}"
                          f"（检出延迟）；故障开始前有 {len(before)} 次报警（误报）。")
                en.append(f"Label {lab}: the first faulty {unit_en[:-1]} in Phase II is #{start + 1}; the first signal comes {after[0] - start} "
                          f"{unit_en} later (detection delay); {len(before)} signals before it are false alarms.")
            else:
                zh.append(f"故障标签 {lab}：第二阶段从第 {start + 1} 个{unit_zh}开始有故障，但之后没有报警（漏报）。")
                en.append(f"Label {lab}: faults from {unit_en[:-1]} #{start + 1} in Phase II are never signalled (missed).")
        if any(i < m for i in bad):
            zh.append("注意：第一阶段里也有带故障标签的行，控制限会被污染；可以把第一阶段改短。")
            en.append("Note: Phase I contains labelled faults, which contaminate the limits; shorten Phase I.")
    return {"zh": zh, "en": en}


def _next_steps(plan: Dict[str, Any], diag: Dict[str, List[str]], ds=None) -> List[Dict[str, str]]:
    out = [{"page": "cc", "zh": "在质量控制图页继续调整（剔除点、换图、改规则）", "en": "Fine-tune on Control charts"}]
    text = " ".join(diag["zh"])
    if "自相关" in text:
        out.append({"page": "forecast", "zh": "预测页：ARIMA 残差控制图", "en": "Forecast: ARIMA residual chart"})
    if plan.get("label_col"):
        out.append({"page": "cmp", "zh": "多图对比：同一份带标签数据比较各控制图", "en": "Chart comparison on the labelled data"})
    out.append({"page": "analysis", "zh": "统计分析：正态性检验和过程能力", "en": "Statistical analysis: normality and capability"})
    out.append({"page": "alarm", "zh": "可解释报警：报警从哪行开始、是什么变化", "en": "Explainable alarms: where and what changed"})
    if plan.get("by") or (ds is not None and len(_numeric_cols(ds)) >= 2):
        out.append({"page": "msa", "zh": "多元与测量：方差分析 / 多元监控 / 量具研究", "en": "Multivariate & MSA: ANOVA, multivariate charts, gauge study"})
    out.append({"page": "health", "zh": "数据体检：分布、自相关、变点", "en": "Data health check"})
    out.append({"page": "paper", "zh": "写进论文初稿（“从分析结果填入”）", "en": "Into the paper draft (fill from analysis results)"})
    out.append({"page": "project", "zh": "导出项目（数据、设置、结果和图）", "en": "Export the project"})
    return out


def case_interpretation(res: Dict[str, Any], plan: Dict[str, Any], diag: Dict[str, List[str]]) -> Dict[str, Any]:
    """控制图的规则解读加上这次案例诊断：主要发现里放诊断，标题写明是哪份数据、哪张图。
    论文初稿的“从分析结果填入”、报告和 AI 助手读的是这一份。"""
    import copy
    base = copy.deepcopy(res.get("interpretation") or {})
    out: Dict[str, Any] = {"level": base.get("level", "info")}
    mix = rule_mix(plan, res)
    name = res.get("chart_name") or {}
    for lang in ("zh", "en"):
        d = dict(base.get(lang) or {})
        chart = (name.get(lang) if isinstance(name, dict) else None) or plan["chart"]
        lead = (f"案例分析（{plan['dataset_name']}，{chart}，第一阶段 {plan['phase1']} 个{'子组' if plan['subgrouped'] else '点'}）"
                if lang == "zh" else
                f"Case study ({plan['dataset_name']}, {chart}, Phase I = {plan['phase1']} {'subgroups' if plan['subgrouped'] else 'points'})")
        head = str(d.get("headline") or "")
        if mix and mix["dominated"]:
            # 报警主要来自灵敏化规则、只看 3σ 时与受控相容：不写“过程失控”，写明规则组合的在控 ARL₀
            a0 = f"{mix['arl0']:.0f}"
            k1 = len(mix["rule1"][2])
            head = (f"有报警，但主要来自灵敏化判异规则（所用规则合在一起在控 ARL₀≈{a0}，受控时也常误报）；"
                    f"第二阶段只按 3σ 规则有 {k1} 个点超限，与受控时的预期相容，单凭这些不能断定过程失控"
                    if lang == "zh" else
                    f"there are signals, but mainly from the sensitizing rules (the rules together give an in-control ARL₀ ≈ {a0}, "
                    f"so false alarms are common); counting the 3σ rule alone, {k1} Phase II point(s) are beyond the limits, which is "
                    "consistent with an in-control process, so these signals alone do not show it is out of control")
            out["level"] = "warn"
        d["headline"] = f"{lead}：{head}" if lang == "zh" and head else (f"{lead}: {head}" if head else lead)
        d["findings"] = list(diag.get(lang) or []) + [x for x in (d.get("findings") or []) if x not in (diag.get(lang) or [])]
        out[lang] = d
    return out


def run_api(req: Dict[str, Any]) -> Dict[str, Any]:
    from . import cc_api
    from .health_api import jsonable
    req = req or {}
    ds = _dataset(req)
    over = {k: req.get(k) for k in ("column", "by", "chart", "label_col") if req.get(k) not in (None, "")}
    if "phase1" in req and req.get("phase1") not in (None, ""):
        # 范围（2 到 总点数 − 1）在 plan_case 里按这份数据检查，报错里写明有效范围
        over["phase1"] = _num(req, "phase1", None, None, None, int, label="第一阶段点数")
    if over.get("chart") and over["chart"] not in ("imr", "xbar_r", "xbar_s", "c", "ewma", "cusum"):
        raise InputError("一键案例分析的控制图须为 imr、xbar_r、xbar_s、c、ewma 或 cusum；其他图请在质量控制图页画")
    if over.get("chart") in ("imr", "c") and "by" not in over:
        over["by"] = None
    plan = plan_case(ds, over)
    creq = _chart_req(ds, plan)
    res = cc_api.control_chart(creq)
    diag = diagnose(ds, plan, res)
    return jsonable({"plan": plan, "request": creq, "result": res, "diagnosis": diag,
                     "arl0": design_arl0(plan, res), "case_interpretation": case_interpretation(res, plan, diag),
                     "next": _next_steps(plan, diag, ds)})


ROUTES = {
    "/api/case/datasets": datasets_api,
    "/api/case/open": open_api,
    "/api/case/run": run_api,
}
