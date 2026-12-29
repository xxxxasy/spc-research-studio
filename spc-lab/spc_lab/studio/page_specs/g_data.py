"""AI 操作页面：“数据”页（整理、数据预览的筛选排序和各列概况、数据体检、常用文献数据结构、结构与故障视图）和
“案例应用 → 真实数据集”页（载入真实数据、案例分析）的参数清单。窗口一侧见 static/pagedrive_data.js。

各参数的 default 都对照过页面刚打开、什么都不改时输入框里的值（index.html、data.js、datapreview.js、health.js、
structviz.js、cases.js）。页面上本来就没有的设置（例如整理时新数据集的名称）不硬填：drivable 返回原因，改在后台算。
"""
from __future__ import annotations

from typing import Any, Dict

from ..page_drive import _p

# ---------------------------------------------------------------- 共用
TF_OPS = {"select": "只保留所选列", "dropna": "删去所选列有缺失的行", "subgroup": "按固定大小加子组列",
          "stack": "所选列合成一列（宽表转长表）", "diff": "所选列做一阶差分"}
FILTER_OPS = ("=", "!=", ">", ">=", "<", "<=", "contains", "missing", "present")
FILTER_OP_TEXT = {"=": "=", "!=": "≠", ">": ">", ">=": "≥", "<": "<", "<=": "≤", "contains": "包含",
                  "missing": "缺失", "present": "非缺失"}
CASE_CHARTS = {"imr": "I-MR 图（单值-移动极差）", "xbar_r": "X̄-R 图", "xbar_s": "X̄-S 图", "c": "C 图（缺陷数）",
               "ewma": "EWMA 图", "cusum": "CUSUM 图"}       # cases.js 的 CS_CHARTS（“改设置重新分析”里的控制图下拉框）
REAL_KINDS = {"builtin": "内置真实数据", "public": "已下载的公开数据集", "library": "“我的数据集”库里的导入数据",
              "mine": "你导入的数据"}
STRUCT_N_DEFAULT = 500      # structviz.js：sv_n 默认 500
STRUCT_SEED_DEFAULT = 1     # structviz.js：sv_seed 默认 1


def _PD():
    from .. import page_drive
    return page_drive


def _err(msg: str):
    return _PD().PageInputError(msg)


def _need_dataset(a: Dict[str, Any]) -> None:
    if not a.get("dataset"):
        raise _err("没有给出数据集编号（dataset），这一步没有运行")


def _ds_info(ds_id: Any) -> Dict[str, Any]:
    from ..store import STORE
    for d in STORE.list():
        if d.get("id") == ds_id:
            return d
    return {}


def _ds_name(ds_id: Any) -> str:
    return str(_ds_info(ds_id).get("name") or ds_id)


def _cols_text(cols: Any) -> str:
    return "、".join(str(c) for c in cols) if isinstance(cols, list) and cols else ""


def _raw_ok() -> bool:
    try:
        from .. import ai_tools
        return bool(ai_tools._raw_ok())
    except Exception:   # noqa: BLE001
        return False


def _slim(r: Any, drop=()) -> Any:
    from .. import ai_tools
    return ai_tools._slim(r, drop)


# ====================================================================== 整理当前数据集（/api/data/transform）
def _tf_extra(a, full, used, warns):
    _need_dataset(a)
    if a.get("op") is None:
        raise _err("没有说要做哪种整理（op：select、dropna、subgroup、stack、diff），这一步没有运行")
    cols = full.get("columns")
    if cols is not None and (not isinstance(cols, list) or not all(isinstance(c, str) for c in cols)):
        raise _err("所选列（columns）须为列名列表")
    if full.get("op") == "diff" and a.get("group") is None:
        full.pop("group", None)
        used.append({"name": "group", "label": "一阶差分的分组列", "value": None, "text": "不分组"})


def _tf_drivable(p):
    extra = [k for k in ("name", "new_name") if p.get(k) not in (None, "")]
    if extra:
        what = {"name": "子组编号列的列名", "new_name": "新数据集的名称"}
        return "“数据”页的“整理当前数据集”没有填" + "、".join(what[k] for k in extra) + "的输入框（页面上按默认名称）"
    return None


def _tf_check(params, req):
    """所选列：页面上的多选框按数据集里的列顺序发出；只保留列、合成一列时顺序有关系，按顺序核对，其余按集合核对。"""
    PD = _PD()
    bad = []
    for k in ("dataset", "op", "size", "group", "keep"):
        if params.get(k) is not None and not PD._same(params.get(k), req.get(k)):
            bad.append(f"{k} 要 {params.get(k)}，页面上是 {req.get(k)}")
    want, got = list(params.get("columns") or []), list(req.get("columns") or [])
    same = want == got if params.get("op") in ("select", "stack") else sorted(want) == sorted(got)
    if not same and (want or params.get("op") in ("select", "dropna", "stack", "diff")):
        bad.append(f"所选列 要 {want}，页面上是 {got}")
    return bad


def _tf_summary(req, result):
    ds = result.get("dataset") or {}
    PD = _PD()
    from .. import assistant as A
    op = req.get("op")
    out = {"dataset": A._ds_brief(ds), "note": result.get("note"), "used_settings": req}
    cols = _cols_text(req.get("columns"))
    how = TF_OPS.get(op, str(op))
    if op == "subgroup":
        how = f"每 {PD._fmt(req.get('size'))} 行加一个子组编号"
    elif op == "diff" and req.get("group"):
        how += f"（按 {req.get('group')} 分组）"
    line = (f"在“数据”页整理了数据集“{_ds_name(req.get('dataset'))}”：{how}" + (f"（所选列 {cols}）" if cols else "")
            + f"，生成新数据集“{ds.get('name')}”（{ds.get('rows')} 行 × {len(ds.get('columns') or [])} 列）")
    if result.get("note"):
        line += f"：{result.get('note')}"
    return out, line


TRANSFORM_PARAMS = [
    _p("dataset", "数据集", kind="dataset"),
    _p("op", "整理操作", kind="choice", choices=TF_OPS),
    _p("columns", "所选列", kind="list", when=lambda a: False),
    _p("size", "每几行一个子组", 5, kind="int", hard=(1, 10000, True, True), warn=(2, 25),
       when=lambda a: a.get("op") == "subgroup"),
    _p("group", "一阶差分的分组列", kind="column", when=lambda a: False),
    _p("keep", "保留原列（差分放进新列）", False, kind="bool", when=lambda a: a.get("op") == "diff"),
    _p("name", "子组编号列的列名", kind="text", when=lambda a: False),
    _p("new_name", "新数据集的名称", kind="text", when=lambda a: False),
]


# ====================================================================== 数据预览：筛选和排序（/api/data/explore）
def _ex_extra(a, full, used, warns):
    _need_dataset(a)
    fl = a.get("filters")
    if fl is None:
        fl = []
    if not isinstance(fl, list):
        raise _err("筛选条件（filters）须为列表")
    if len(fl) > 6:
        raise _err(f"筛选条件最多 6 个，收到 {len(fl)} 个，这一步没有运行")
    clean = []
    for i, f in enumerate(fl):
        if not isinstance(f, dict) or not f.get("column"):
            raise _err(f"第 {i + 1} 个筛选条件须写明列（column）")
        op = str(f.get("op") or "=")
        if op not in FILTER_OPS:
            raise _err(f"第 {i + 1} 个筛选条件的运算符“{op}”不认识（可选：{' '.join(FILTER_OPS)}）")
        v = f.get("value")
        if op not in ("missing", "present") and (v is None or str(v).strip() == ""):
            raise _err(f"第 {i + 1} 个筛选条件（{f.get('column')} {FILTER_OP_TEXT[op]}）没有给值")
        g = {"column": str(f["column"]), "op": op}
        if op not in ("missing", "present"):
            g["value"] = v
        clean.append(g)
    full["filters"] = clean
    s = a.get("sort")
    if s is not None:
        if not isinstance(s, dict) or not s.get("column"):
            raise _err("排序（sort）须写明列（column）")
        full["sort"] = {"column": str(s["column"]), "desc": bool(s.get("desc"))}


def _ex_check(params, req):
    """筛选条件按顺序逐个核对（页面上的值是文字框里的原文），排序核对列和方向；limit 不是页面上的设置。"""
    PD = _PD()
    bad = []
    if params.get("dataset") != req.get("dataset"):
        bad.append(f"数据集 要 {params.get('dataset')}，页面上是 {req.get('dataset')}")
    want, got = params.get("filters") or [], req.get("filters") or []
    if len(want) != len(got):
        bad.append(f"筛选条件 要 {len(want)} 个，页面上是 {len(got)} 个")
    else:
        for i, (w, g) in enumerate(zip(want, got)):
            if w["column"] != g.get("column") or w["op"] != g.get("op") or \
                    ("value" in w and not PD._same(w["value"], str(g.get("value", "")).strip())):
                bad.append(f"第 {i + 1} 个筛选条件 要 {w}，页面上是 {g}")
    ws, gs = params.get("sort"), req.get("sort")
    if (ws or None) != (gs or None) and not (ws and gs and ws["column"] == gs.get("column") and bool(ws["desc"]) == bool(gs.get("desc"))):
        bad.append(f"排序 要 {ws}，页面上是 {gs}")
    return bad


def _ex_summary(req, result):
    PD = _PD()
    fl = req.get("filters") or []
    out = {"dataset": result.get("dataset"), "columns": result.get("columns"), "matched": result.get("total"),
           "rows_total": result.get("all"), "rows_shown_on_page": len(result.get("rows") or []),
           "used_settings": {k: req.get(k) for k in ("filters", "sort")},
           "note": "符合条件的行显示在“数据”页的数据预览表里；原始数据行没有交给 AI。"}
    conds = "，".join(f"{f.get('column')} {FILTER_OP_TEXT.get(f.get('op'), f.get('op'))}"
                     + ("" if f.get("op") in ("missing", "present") else f" {f.get('value')}") for f in fl)
    s = req.get("sort")
    how = []
    if conds:
        how.append(f"按 {conds} 筛选")
    if s:
        how.append(f"按 {s.get('column')} {'降序' if s.get('desc') else '升序'}排序")
    shown = len(result.get("rows") or [])
    line = (f"在“数据”页的数据预览里把数据集“{_ds_name(req.get('dataset'))}”" + ("、".join(how) if how else "按原顺序显示")
            + f"：{result.get('total')} / {result.get('all')} 行符合条件"
            + (f"，页面上显示前 {shown} 行" if shown < (result.get("total") or 0) else ""))
    return out, line


EXPLORE_PARAMS = [
    _p("dataset", "数据集", kind="dataset"),
    _p("filters", "筛选条件", kind="list", when=lambda a: False),
    _p("sort", "排序", kind="dict", when=lambda a: False),
    _p("limit", "交给 AI 的行数", kind="int", when=lambda a: False),
]


# ====================================================================== 数据预览：各列概况（/api/data/profile）
def _pf_extra(a, full, used, warns):
    _need_dataset(a)


def _pf_summary(req, result):
    cols = []
    for c in result.get("columns") or []:
        c = dict(c)
        c.pop("hist", None)
        if not _raw_ok():
            c.pop("top", None)       # 文字列出现最多的取值也是原始内容
        cols.append(c)
    out = {"dataset": result.get("dataset"), "rows": result.get("rows"), "columns": cols}
    miss = [f"{c['name']} 缺 {c.get('missing')} 个" for c in cols if (c.get("missing") or 0) > 0]
    num = sum(1 for c in cols if c.get("kind") == "number")
    line = (f"在“数据”页打开了数据集“{_ds_name(req.get('dataset'))}”的预览：{result.get('rows')} 行 × {len(cols)} 列"
            f"（数值列 {num} 个），" + ("有缺失：" + "，".join(miss[:8]) if miss else "没有缺失值"))
    return out, line


PROFILE_PARAMS = [_p("dataset", "数据集", kind="dataset")]


# ====================================================================== 数据体检（/api/health/check）
def _hc_extra(a, full, used, warns):
    _need_dataset(a)
    cols = a.get("columns")
    if cols is not None and (not isinstance(cols, list) or not all(isinstance(c, str) for c in cols)):
        raise _err("数值列（columns）须为列名列表")
    if not cols:
        full.pop("columns", None)
        used.append({"name": "columns", "label": "数值列", "value": None, "text": "页面默认勾选的测量列"})
    for k, lab in (("time_col", "时间列"), ("label_col", "标签列（故障标记）")):
        if a.get(k) is None:
            used.append({"name": k, "label": lab, "value": None, "text": "按列名自动识别"})


def _hc_drivable(p):
    if p.get("max_lag") is not None:
        return "“数据”页的数据体检没有“最大滞后阶数”这个输入框"
    return None


def _hc_check(params, req):
    """数值列按集合核对（页面上的多选框按数据集里的列顺序发出）；时间列、标签列给了才核对。"""
    PD = _PD()
    bad = []
    if params.get("dataset") != req.get("dataset"):
        bad.append(f"数据集 要 {params.get('dataset')}，页面上是 {req.get('dataset')}")
    if params.get("columns") and sorted(params["columns"]) != sorted(req.get("columns") or []):
        bad.append(f"数值列 要 {params['columns']}，页面上是 {req.get('columns')}")
    for k in ("time_col", "label_col"):
        if params.get(k) is not None and not PD._same(params[k], req.get(k)):
            bad.append(f"{k} 要 {params[k]!r}，页面上是 {req.get(k)!r}")
    return bad


def _hc_summary(req, result):
    out = _health_out(result)
    m = result.get("metrics") or {}
    inp = result.get("input") or {}
    bad = [((c.get("name") or {}).get("zh") if isinstance(c.get("name"), dict) else c.get("name")) or c.get("key")
           for c in result.get("checks") or [] if c.get("status") in ("bad", "warn")]
    it = result.get("interpretation") or {}
    head = ((it.get("zh") or {}) if isinstance(it, dict) else {}).get("headline") or ""
    status = {"ok": "数据可直接分析", "warn": "有要注意的地方", "bad": "有问题要先处理"}.get(result.get("status"), result.get("status"))
    line = (f"在“数据”页给数据集“{inp.get('name') or _ds_name(req.get('dataset'))}”做了数据体检"
            f"（{m.get('n_rows')} 行，列 {_cols_text(inp.get('columns'))}）：{status}"
            + (f"；要注意：{'、'.join(bad)}" if bad else "") + (f"。{head}" if head else ""))
    return out, line


def _health_out(r):
    adv = r.get("advice") or {}
    rules = [{"id": x.get("id"), "priority": x.get("priority"),
              **{k: (x.get("zh") or {}).get(k) for k in ("title", "action", "why")},
              "charts": [c.get("key") for c in x.get("cc_charts") or []], "cites": x.get("cite_ids")}
             for x in adv.get("rules") or []]
    out = {"input": r.get("input"), "status": r.get("status"),
           "checks": [{k: c.get(k) for k in ("key", "name", "status", "value", "explain")} for c in r.get("checks") or []],
           "summary": (r.get("ai_summary") or {}).get("meta"),
           "advice": {"rules": rules, "plan": adv.get("plan"), "note": adv.get("note")}}
    if r.get("interpretation") is not None:
        out["interpretation"] = r["interpretation"]
    return _slim(out)


HEALTH_PARAMS = [
    _p("dataset", "数据集", kind="dataset"),
    _p("columns", "数值列", kind="list", when=lambda a: False),
    _p("time_col", "时间列", kind="column", when=lambda a: False),
    _p("label_col", "标签列（故障标记）", kind="column", when=lambda a: False),
    _p("max_lag", "最大滞后阶数", kind="int", when=lambda a: False),
]


# ====================================================================== 常用文献数据结构（/api/structures/simulate）
_CAT: Dict[str, Any] = {}


def struct_catalog() -> Dict[str, Any]:
    if not _CAT:
        from .. import structures
        _CAT.update(structures.catalog_api())
    return _CAT


_GREEK = {"mu": "μ", "sigma": "σ", "phi": "φ", "psi": "ψ", "theta": "θ", "delta": "δ", "tau": "τ", "lambda": "λ",
          "rho": "ρ", "beta": "β", "alpha": "α", "gamma": "γ", "nu": "ν", "kappa": "κ", "omega": "ω", "epsilon": "ε"}


def _plain(label: Any) -> str:
    """目录里的叫法带 $\\phi$ 这类公式写法：换成纯文字（φ），给对话里的一句话用。"""
    import re
    t = re.sub(r"\\([A-Za-z]+)", lambda m: _GREEK.get(m.group(1), m.group(1)), str(label or ""))
    return re.sub(r"[${}]", "", t).replace("_", "").strip()


def _range_check(label: str, v: Any, lo: Any, hi: Any, kind: str) -> Any:
    PD = _PD()
    p = _p("x", label, kind="int" if kind == "int" else "number",
           hard=(lo if lo is not None else -1e300, hi if hi is not None else 1e300, True, True))
    fixed, _w = PD._check_value(p, v)
    return fixed


def struct_fault_defaults(s: Dict[str, Any], ftype: str, n: int) -> Dict[str, Any]:
    """页面换到这种故障时各输入框的默认值（structviz.js buildFaultParams）：和结构的默认故障同一种时用它的值；
    τ 没有给时取行数的一半（页面按当时的行数算）；其余用故障目录里的默认值。"""
    cat = struct_catalog()
    meta = cat["faults"].get(ftype)
    out: Dict[str, Any] = {"type": ftype}
    if not meta:
        return out
    df = s["default_fault"] if s["default_fault"].get("type") == ftype else {}
    for p in meta["params"]:
        if p["key"] in df:
            out[p["key"]] = df[p["key"]]
        elif p["key"] == "tau":
            out["tau"] = int(round(n / 2))
        else:
            out[p["key"]] = p.get("default")
    if s.get("viz") == "corr" and ftype != "corr_change":
        out["vars"] = list(df.get("vars") or [0])
    if s.get("viz") in ("layers", "dag"):
        if s.get("viz") == "layers":
            roots = s.get("roots") or []
            out["root"] = df.get("root") if df.get("root") in roots else (roots[0] if roots else None)
        out["mode"] = "propagate"
    return out


def _st_extra(a, full, used, warns):
    PD = _PD()
    cat = struct_catalog()
    key = a.get("structure")
    s = next((x for x in cat["structures"] if x["key"] == key), None)
    if s is None:
        raise _err(f"没有“{key}”这种预设结构（可选：{'、'.join(x['key'] for x in cat['structures'])}），这一步没有运行")
    given = a.get("params") or {}
    if not isinstance(given, dict):
        raise _err("结构参数（params）须为一组“参数名: 值”")
    prm: Dict[str, Any] = {}
    for p in s["params"]:
        k = p["key"]
        lab = f"结构参数 {_plain(p.get('label_zh')) or k}"
        if given.get(k) is None:
            prm[k] = p.get("default")
            used.append({"name": f"params.{k}", "label": lab, "value": p.get("default"), "text": PD._fmt(p.get("default"))})
        elif p.get("kind") == "choice":
            ch = p.get("choices") or [c.get("key") if isinstance(c, dict) else c for c in s.get("templates") or []]
            if str(given[k]) not in [str(c) for c in ch]:
                raise _err(f"{lab}没有“{given[k]}”这个选项（可选：{'、'.join(map(str, ch))}）")
            prm[k] = str(given[k])
        else:
            prm[k] = _range_check(lab, given[k], p.get("lo"), p.get("hi"), p.get("kind"))
    for k, v in given.items():           # 结构没有的参数（例如编辑器的 custom）：留着，由 drivable 说明
        if k not in prm:
            prm[k] = v
    full["params"] = prm
    n = full.get("n")
    f = a.get("fault")
    types = ["none", *s["faults"]]
    if f is None:
        fd = struct_fault_defaults(s, s["default_fault"]["type"], int(n))
        full["fault"] = fd
        used.append({"name": "fault", "label": "故障", "value": fd,
                     "text": _fault_text(fd)})
    else:
        if not isinstance(f, dict):
            raise _err("故障（fault）须为一组设置，例如 {type: mean_shift, delta: 1, tau: 250}")
        ft = str(f.get("type") or "none")
        if ft not in types:
            raise _err(f"“{s['name_zh']}”结构的故障下拉框里没有“{ft}”（可选：{'、'.join(types)}），这一步没有运行")
        if ft == "none":
            full["fault"] = {"type": "none"}
        else:
            fd = struct_fault_defaults(s, ft, int(n))
            meta = cat["faults"][ft]
            out = dict(fd)
            for p in meta["params"]:
                k = p["key"]
                lab = f"故障参数 {_plain(p.get('label_zh')) or k}"
                if f.get(k) is None:
                    used.append({"name": f"fault.{k}", "label": lab, "value": fd.get(k), "text": PD._fmt(fd.get(k))})
                else:
                    out[k] = _range_check(lab, f[k], p.get("lo"), p.get("hi"), p.get("kind"))
            for k, v in f.items():
                if k in ("type",) or k in [p["key"] for p in meta["params"]]:
                    continue
                if k == "vars" and v is not None:
                    if not isinstance(v, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in v):
                        raise _err("故障作用的变量（vars）须为变量编号列表（从 0 起）")
                out[k] = v
            for k in ("vars", "root", "mode"):
                if k in fd and f.get(k) is None:
                    used.append({"name": f"fault.{k}", "label": {"vars": "故障作用的变量", "root": "故障根因变量",
                                                                  "mode": "故障方式"}[k],
                                 "value": fd[k], "text": _fault_part(k, fd[k])})
            full["fault"] = out
    if full["fault"].get("tau") is not None and full["fault"]["tau"] > n:
        warns.append(f"故障起点 τ = {full['fault']['tau']} 超过行数 {n}，生成的数据里不会出现故障")


def _fault_part(k, v):
    if k == "vars":
        return "、".join(f"第 {int(x) + 1} 个" for x in v) if isinstance(v, list) else str(v)
    if k == "mode":
        return {"propagate": "过程故障（沿方程传播）", "sensor": "传感器故障（只改观测值）"}.get(v, str(v))
    return str(v)


_FAULT_KEY_ZH = {"delta": "δ", "tau": "τ", "drift_period": "漂移周期", "period": "周期", "spike_prob": "离群点概率",
                 "mix_prob": "混合比例", "phi_new": "故障后 φ", "corr_new": "故障后相关系数", "seq_gap": "传播间隔"}


def _fault_text(fd):
    PD = _PD()
    if fd.get("type") == "none":
        return "无故障"
    meta = struct_catalog()["faults"].get(fd.get("type")) or {}
    bits = []
    for k, v in fd.items():
        if k == "type" or v is None:
            continue
        if k in ("vars", "root", "mode"):
            bits.append({"vars": "作用于", "root": "根因", "mode": ""}[k] + _fault_part(k, v))
        else:
            bits.append(f"{_FAULT_KEY_ZH.get(k, k)}={PD._fmt(v)}")
    return f"{meta.get('name_zh') or fd.get('type')}（{'，'.join(bits)}）"


def _st_drivable(p):
    cat = struct_catalog()
    s = next((x for x in cat["structures"] if x["key"] == p.get("structure")), None)
    if s is None:
        return None
    extra = [k for k in (p.get("params") or {}) if k not in [x["key"] for x in s["params"]]]
    if "custom" in extra:
        return "“常用文献数据结构”页上的结构编辑器要逐项点改（增删滞后、改相关系数），AI 还不能自动填编辑过的结构"
    if extra:
        return f"“{s['name_zh']}”结构的页面上没有这些参数：{'、'.join(extra)}"
    f = p.get("fault") or {}
    ft = f.get("type") or "none"
    if ft != "none":
        allowed = {"type", *[x["key"] for x in cat["faults"][ft]["params"]]}
        if s.get("viz") == "corr" and ft != "corr_change":
            allowed.add("vars")
        if s.get("viz") in ("layers", "dag"):
            allowed |= {"root", "mode"}
        extra = sorted(set(f) - allowed)
        if extra:
            return f"“{s['name_zh']}”结构的“{ft}”故障在页面上没有这些输入框：{'、'.join(extra)}"
    return None


def _st_check(params, req):
    PD = _PD()
    bad = []
    for k in ("structure", "n", "seed"):
        if not PD._same(params.get(k), req.get(k)):
            bad.append(f"{k} 要 {params.get(k)}，页面上是 {req.get(k)}")
    if params.get("name") and params.get("name") != req.get("name"):
        bad.append(f"名称 要 {params.get('name')}，页面上是 {req.get('name')}")
    rp = req.get("params") or {}
    for k, v in (params.get("params") or {}).items():
        if not PD._same(v, rp.get(k)):
            bad.append(f"结构参数 {k} 要 {v}，页面上是 {rp.get(k)}")
    wf, gf = params.get("fault") or {"type": "none"}, req.get("fault") or {"type": "none"}
    if (wf.get("type") or "none") != (gf.get("type") or "none"):
        bad.append(f"故障 要 {wf.get('type')}，页面上是 {gf.get('type')}")
    else:
        for k, v in wf.items():
            if k == "type" or v is None or (k == "root" and k not in gf):
                continue
            if not PD._same(v, gf.get(k)):
                bad.append(f"故障参数 {k} 要 {v}，页面上是 {gf.get(k)}")
    return bad


def _st_summary(req, result):
    from .. import assistant as A
    ds = result.get("dataset") or {}
    cat = struct_catalog()
    s = next((x for x in cat["structures"] if x["key"] == req.get("structure")), {})
    out = {"dataset": A._ds_brief(ds), "used_settings": {k: req.get(k) for k in ("structure", "params", "fault", "n", "seed")}}
    if result.get("warnings"):
        out["warnings"] = result["warnings"]
    f = req.get("fault") or {}
    fz = (cat["faults"].get(f.get("type")) or {}).get("name_zh") if f else None
    ftxt = "无故障" if not f or f.get("type") in (None, "none") else \
        f"{fz or f.get('type')}" + (f" δ={_PD()._fmt(f.get('delta'))}" if f.get("delta") is not None else "") + \
        (f"，从第 {f.get('tau')} 行开始" if f.get("tau") is not None else "")
    line = (f"在“数据”页按“{s.get('name_zh') or req.get('structure')}”结构生成了数据集“{ds.get('name')}”"
            f"（{ds.get('rows')} 行 × {len(ds.get('columns') or [])} 列，{ftxt}，随机种子 {req.get('seed')}）")
    return out, line


STRUCT_PARAMS = [
    _p("structure", "预设结构", kind="text", when=lambda a: False),
    _p("params", "结构参数", kind="dict", when=lambda a: False),
    _p("fault", "故障", kind="dict", when=lambda a: False),
    _p("n", "行数（时刻数 / 廓线条数）", STRUCT_N_DEFAULT, kind="int", hard=(10, 100000, True, True)),
    _p("seed", "随机种子", STRUCT_SEED_DEFAULT, kind="int", hard=(0, 2 ** 31 - 1, True, True)),
    _p("name", "名称", kind="text", when=lambda a: False),
]


# ====================================================================== 结构与故障视图（/api/structures/dataset_view）
def _fv_summary(req, result):
    out = _slim(dict(result), drop=("series", "paths", "x", "y", "t", "corr_before", "corr_after"))
    vars_ = result.get("vars") or []
    onset = result.get("onset")
    line = f"在“数据”页打开了数据集“{result.get('name') or _ds_name(req.get('dataset'))}”的结构与故障视图"
    if result.get("tau"):
        line += f"：故障从第 {result.get('tau')} 行开始"
        if result.get("fault"):
            line += f"（{result.get('fault')}）"
        aff = onset if isinstance(onset, dict) else {}
        hit = [v for v in aff if aff.get(v) is not None] if aff else []
        if hit:
            line += f"，受影响的变量：{'、'.join(map(str, hit[:8]))}"
    else:
        line += "：这份数据没有故障"
    if vars_:
        out["vars_shown"] = vars_[:8]
    return out, line


VIEW_PARAMS = [_p("dataset", "数据集", kind="dataset")]


# ====================================================================== 真实数据集：载入（/api/case/open）、案例分析（/api/case/run）
def _op_extra(a, full, used, warns):
    k = a.get("kind")
    if k is None:
        raise _err("没有说是哪一类真实数据（kind：builtin、public、library、mine），这一步没有运行")
    if k == "builtin" and not a.get("key"):
        raise _err("载入内置数据要给出 key（list_real_datasets 列出），这一步没有运行")
    if k == "public" and not (a.get("key") or a.get("name")):
        raise _err("载入公开数据集要给出 key 或 name，这一步没有运行")
    if k in ("library", "mine") and not a.get("id"):
        raise _err("载入“我的数据集”或导入的数据要给出 id，这一步没有运行")


def _op_summary(req, result):
    from .. import assistant as A
    ds = result.get("dataset") or {}
    plan = result.get("plan") or {}
    out = {"dataset": A._ds_brief(ds), "plan": plan}
    unit = "个子组" if plan.get("subgrouped") else "个点"
    line = (f"在“真实数据集”页载入了“{ds.get('name')}”（{ds.get('rows')} 行），数据集编号 {ds.get('id')}；"
            f"页面接着按自动设置做了案例分析（列 {plan.get('column')}，{CASE_CHARTS.get(plan.get('chart'), plan.get('chart'))}，"
            f"前 {plan.get('phase1')} {unit}估计控制限）")
    return out, line


def _cs_extra(a, full, used, warns):
    _need_dataset(a)
    for k, lab in (("column", "数据列"), ("chart", "控制图"), ("phase1", "第一阶段点数")):
        if a.get(k) is None:
            used.append({"name": k, "label": lab, "value": None, "text": "按数据自动选择（页面默认）"})


def _cs_drivable(p):
    if p.get("label_col"):
        return "“真实数据集”页的案例分析没有“标签列”这个输入框"
    if p.get("by") and p.get("chart") and p.get("chart") not in ("xbar_r", "xbar_s"):
        return "“真实数据集”页只有 X̄-R、X̄-S 图才用子组列"
    return None


def _cs_summary(req, result):
    PD = _PD()
    from .. import assistant as A
    plan = result.get("plan") or {}
    r = result.get("result") or {}
    out = {"plan": plan, "chart": A.slim_chart(r), "diagnosis": (result.get("diagnosis") or {}).get("zh")
           if isinstance(result.get("diagnosis"), dict) else result.get("diagnosis"),
           "arl0": result.get("arl0"), "next": result.get("next"), "used_settings": result.get("request")}
    ci = result.get("case_interpretation")
    out = _slim(out)
    if ci is not None:
        out["interpretation"] = ci
    ff = PD._first_flag(r)
    n = sum(int(p.get("n_flagged") or 0) for p in r.get("panels") or [])
    name = r.get("chart_name")
    if isinstance(name, dict):
        name = name.get("zh") or name.get("en")
    unit = "个子组" if plan.get("subgrouped") else "个点"
    a0 = (result.get("arl0") or {}).get("arl")
    out["first_alarm_point"] = ff[0] if ff else None
    line = (f"在“真实数据集”页对“{plan.get('dataset_name')}”做了案例分析（列 {plan.get('column')}"
            + (f"，子组列 {plan.get('by')}" if plan.get("by") else "") + f"，{name or plan.get('chart')}，"
            f"前 {plan.get('phase1')} {unit}估计控制限）："
            + (f"第 {ff[0]} 个点第一次报警，共 {n} 个报警点" if ff else "没有报警点")
            + (f"；在控 ARL₀≈{round(a0)}" if a0 else ""))
    return out, line


OPEN_PARAMS = [
    _p("kind", "数据来源", kind="choice", choices=REAL_KINDS),
    _p("key", "数据集的键", kind="text", when=lambda a: False),
    _p("id", "数据集编号", kind="text", when=lambda a: False),
    _p("name", "公开数据集名称", kind="text", when=lambda a: False),
]
CASE_PARAMS = [
    _p("dataset", "数据集", kind="dataset"),
    _p("column", "数据列", kind="column"),
    _p("chart", "控制图", kind="choice", choices=CASE_CHARTS),
    _p("by", "子组列（X̄ 图用）", kind="column", when=lambda a: False),
    _p("phase1", "第一阶段点数（子组数）", kind="int", hard=(2, 10 ** 7, True, True)),
    _p("label_col", "标签列", kind="column", when=lambda a: False),
]


SPECS = {
    "transform_dataset": {
        "page": "data", "title": "数据 · 整理当前数据集", "api": "/api/data/transform", "params": TRANSFORM_PARAMS,
        "resolve_extra": _tf_extra, "drivable": _tf_drivable, "check": _tf_check, "summarize": _tf_summary,
        "what": "整理数据",
        "catalog_note": "在数据集预览下面的“整理当前数据集”里选列、点对应的按钮；columns 不给时一列也不选。"
                        "页面上没有新数据集名称（new_name）和子组列名（name）的输入框，给了时改在后台算。"},
    "filter_dataset_rows": {
        "page": "data", "title": "数据 · 数据预览", "api": "/api/data/explore", "params": EXPLORE_PARAMS,
        "resolve_extra": _ex_extra, "check": _ex_check, "summarize": _ex_summary, "what": "筛选数据行",
        "catalog_note": "在数据集预览的筛选条里逐个加条件、点列名排序（点一次升序、两次降序）；页面上显示前 200 行，"
                        "原始行不交给 AI，只返回符合条件的行数。"},
    "profile_dataset": {
        "page": "data", "title": "数据 · 数据集预览", "api": "/api/data/profile", "params": PROFILE_PARAMS,
        "resolve_extra": _pf_extra, "summarize": _pf_summary, "what": "查看各列概况",
        "catalog_note": "就是在“数据”页点这份数据集的“预览”：页面上显示各列概况卡片和数据表。"},
    "data_health_check": {
        "page": "data", "title": "数据 · 数据体检", "api": "/api/health/check", "params": HEALTH_PARAMS,
        "resolve_extra": _hc_extra, "drivable": _hc_drivable, "check": _hc_check, "summarize": _hc_summary,
        "what": "数据体检",
        "catalog_note": "columns 不给时用页面默认勾选的测量列；time_col、label_col 不给时页面按列名自动识别，给 \"\" 表示不用；"
                        "页面上没有 max_lag 的输入框。"},
    "structure_simulate": {
        "page": "data", "title": "数据 · 常用文献数据结构", "api": "/api/structures/simulate", "params": STRUCT_PARAMS,
        "resolve_extra": _st_extra, "drivable": _st_drivable, "check": _st_check, "summarize": _st_summary,
        "what": "按预设结构生成数据",
        "catalog_note": "params 里没给的结构参数用这种结构的默认值；fault 不给时用这种结构的默认故障（τ 取行数的一半），"
                        "给 {type: none} 为无故障。structure_catalog(key) 列出参数和可用故障。"},
    "dataset_fault_view": {
        "page": "data", "title": "数据 · 数据集预览", "api": "/api/structures/dataset_view", "params": VIEW_PARAMS,
        "resolve_extra": _pf_extra, "summarize": _fv_summary, "what": "查看故障视图",
        "catalog_note": "就是在“数据”页点这份数据集的“预览”：模拟数据的预览里有“结构与故障视图”。"},
    "open_real_dataset": {
        "page": "cases", "title": "真实数据集", "api": "/api/case/open", "params": OPEN_PARAMS,
        "resolve_extra": _op_extra, "summarize": _op_summary, "what": "载入真实数据",
        "catalog_note": "就是在“真实数据集”页点这份数据的“用这个数据做案例分析”：页面载入后接着按自动设置做一次案例分析。"},
    "run_case_analysis": {
        "page": "cases", "title": "真实数据集 · 案例分析", "api": "/api/case/run", "params": CASE_PARAMS,
        "resolve_extra": _cs_extra, "drivable": _cs_drivable, "summarize": _cs_summary, "what": "案例分析",
        "catalog_note": "只能分析列在“真实数据集”页上的数据（内置、已下载的公开数据、导入的数据）；column、chart、phase1 "
                        "不给时页面按数据自动选择；by 只对 xbar_r / xbar_s 有用；页面上没有 label_col 的输入框。"},
}
