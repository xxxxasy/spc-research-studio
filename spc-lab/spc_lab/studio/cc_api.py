"""质量控制图页的计算接口：/api/stats/chart（各种控制图）与 /api/stats/rules_arl（判异规则组合的在控 ARL₀）。

在 stats.control / stats.control_ext 的基础上处理页面上的流程：
  - 判异规则：预设（1 / we / nelson）或自选规则编号，rule_params 改各规则的参数；
  - 第一阶段：phase1（前几个点 / 子组估计控制限）、exclude（剔除的点，从 1 数）、auto_exclude（自动迭代：
    剔除第一阶段里触发规则的点后重算，直到没有新的失控点或达到轮数，每轮写进 rounds 日志）；
  - 分阶段（stages）：stage 列每变一次值开始一个新阶段，每个阶段单独估计控制限，图上画成台阶；
  - 控制限依据：limits_from = estimate（从数据估计）或 known（用给定的历史 / 标准参数 mu、sigma、p0）；
  - 画图前可做 Box-Cox 或 Johnson 变换；
  - 子组按"每几行"划分时，不完整的子组（只有 1 个值）默认丢弃并告知，也可以选择保留（子组大小可变）；
  - annotations：用户在图上加的文字标注，原样（检查后）带回结果，随结果保存、导出和写进报告。
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from .. import stats
from ..stats import control as cc
from ..stats import control_ext as cx
from ..stats import runrules as RR
from .api import InputError, _dataset, _num, field_name
from . import interpret

LOCATION_KEYS = {"I", "Xbar", "Z"}          # 用正态判异规则的位置图面板（ARL₀ 对它们成立）
EXCLUDABLE = {"imr", "mr", "xbar_r", "xbar_s", "p", "np", "u", "c", "laney_p", "laney_u", "ewma", "cusum", "ma",
              "imr_r", "imr_s", "t2", "gv", "g", "t", "np_sign", "np_wilcoxon"}
SUBGROUPED = {"xbar_r", "xbar_s", "imr_r", "imr_s", "t2", "gv", "np_sign", "np_wilcoxon"}
OPT_SUBGROUP = {"ewma", "cusum", "ma"}       # 子组可有可无
VARIABLE = {"imr", "mr", "xbar_r", "xbar_s", "ewma", "cusum", "ma", "imr_r", "imr_s", "np_sign", "np_wilcoxon"}
MAX_ANN = 100


# ------------------------------------------------------------------ 小工具
def _col(ds, name: Any, label: str = "数据列") -> np.ndarray:
    if not isinstance(name, str) or name not in ds.columns:
        raise InputError(f"请选择{label}")
    if not ds.is_numeric(name):
        raise InputError(f"列「{name}」不是数值列")
    return ds.numeric(name)


def _opt_float(req: Dict[str, Any], key: str) -> Optional[float]:
    v = req.get(key)
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        raise InputError(f"{field_name(key)}须为数字", field=key)
    try:
        v = float(v)
    except (TypeError, ValueError, OverflowError):
        raise InputError(f"{field_name(key)}须为数字", field=key)
    if not math.isfinite(v):
        raise InputError(f"{field_name(key)}须为数字（不能是无穷大或“非数”）", field=key)
    if abs(v) > 1e15:
        raise InputError(f"{field_name(key)}太大了（绝对值须不超过 10¹⁵），请检查是否多打了几位", field=key)
    return v


def _labels(ds, name: Any, what: str = "分组列") -> List[Any]:
    if not isinstance(name, str) or name not in ds.columns:
        raise InputError(f"请选择{what}")
    col = ds.columns[name]
    if ds.is_numeric(name):
        return [None if not math.isfinite(v) else (int(v) if float(v).is_integer() else float(v)) for v in col]
    return [None if v == "" else v for v in col]


def parse_points(v: Any, what: str = "剔除的点", field: Optional[str] = "exclude") -> List[int]:
    """“3, 7-9, 12” 或 [3, 7, 8] → 从 1 数的点号列表（去重排序）。"""
    if v in (None, "", []):
        return []
    out: List[int] = []
    if isinstance(v, str):
        for part in re.split(r"[,，;；\s]+", v.strip()):
            if not part:
                continue
            m = re.fullmatch(r"(\d+)\s*[-–~～]\s*(\d+)", part)
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                if b < a or b - a > 5000:
                    raise InputError(f"{what}的范围“{part}”无效", field=field)
                out.extend(range(a, b + 1))
            elif part.isdigit():
                out.append(int(part))
            else:
                raise InputError(f"{what}只能写点的序号，如 3, 7-9", field=field)
    elif isinstance(v, list):
        for x in v:
            try:
                f = float(x)
            except (TypeError, ValueError):
                raise InputError(f"{what}须为整数序号", field=field)
            if not f.is_integer():
                raise InputError(f"{what}须为整数序号", field=field)
            out.append(int(f))
    else:
        raise InputError(f"{what}格式无效", field=field)
    if any(i < 1 for i in out):
        raise InputError(f"{what}的序号从 1 开始", field=field)
    if len(out) > cc.MAX_POINTS:
        raise InputError(f"{what}太多", field=field)
    return sorted(set(out))


def _rules(req: Dict[str, Any]) -> Dict[str, Any]:
    rules = req.get("rules", "we")
    if not (isinstance(rules, (str, list))):
        raise InputError("判异规则格式无效")
    try:
        tests = list(cc._tests(rules))
        params = RR.normalize_params(req.get("rule_params"), preset=rules if isinstance(rules, str) else None)
    except stats.StatsError as e:
        raise InputError(str(e), field=getattr(e, "field", None))     # field = R1_k 这样：网页贴到规则 1 的 k 框旁
    if not tests:
        raise InputError("至少选 1 条判异规则")
    return {"tests": tests, "params": params, "name": rules if isinstance(rules, str) else "custom"}


def annotations(v: Any) -> List[Dict[str, Any]]:
    """检查用户标注：[{panel, i, i2?, text}]，i 为点的下标（从 0 数），i2 给出时表示一段区间。"""
    if v in (None, ""):
        return []
    if not isinstance(v, list):
        raise InputError("标注格式无效")
    if len(v) > MAX_ANN:
        raise InputError(f"标注最多 {MAX_ANN} 条")
    out = []
    for a in v:
        if not isinstance(a, dict):
            raise InputError("标注格式无效")
        text = str(a.get("text") or "").strip()
        if not text:
            continue
        if len(text) > 200:
            raise InputError("每条标注最多 200 个字")
        def _whole(x):
            f = float(x)
            if not math.isfinite(f) or not f.is_integer():
                raise ValueError
            return int(f)
        try:
            i = _whole(a.get("i"))
            i2 = _whole(a["i2"]) if a.get("i2") not in (None, "") else None
        except (TypeError, ValueError, OverflowError):
            raise InputError("标注的点号须为整数")
        if i < 0 or (i2 is not None and i2 < i):
            raise InputError("标注的点号无效")
        item = {"panel": str(a.get("panel") or ""), "i": i, "text": text}
        if i2 is not None and i2 != i:
            item["i2"] = i2
        out.append(item)
    return out


def _transform(x: np.ndarray, kind: str, lam: Optional[float]) -> (np.ndarray, Optional[Dict[str, Any]]):
    if kind in (None, "", "none"):
        return x, None
    fin = x[np.isfinite(x)]
    if kind == "boxcox":
        if fin.size < 3 or np.any(fin <= 0):
            raise InputError("Box-Cox 变换要求数据全部为正数")
        try:
            bc = stats.boxcox_lambda(fin)
        except stats.StatsError as e:
            raise InputError(str(e))
        use = bc["lambda"] if lam is None else float(lam)
        y = np.where(np.isfinite(x), stats.boxcox(np.where(x > 0, x, 1.0), use), np.nan)
        return y, {"kind": "boxcox", "lambda_mle": round(bc["lambda"], 4), "lambda_used": round(use, 4),
                   "lambda_ci": [round(v, 3) for v in bc["ci"]] if bc.get("ci") else None,
                   "lambda_rounded": bc["rounded"]}
    if kind == "johnson":
        return _johnson(x)
    raise InputError("变换须为 none、boxcox 或 johnson")


def _johnson(x: np.ndarray):
    """Johnson 变换（Slifker & Shapiro 1980 的四分位数法选族，Chou, Polansky & Mason 1998 的选优），拟合在 stats/johnson.py。"""
    try:
        from ..stats import johnson as jn
    except ImportError:          # 拟合模块缺失时给出提示，而不是报内部错误
        raise InputError("Johnson 变换的拟合模块（spc_lab/stats/johnson.py）不可用，请先用 Box-Cox 变换")
    fin = x[np.isfinite(x)]
    try:
        fit = jn.johnson_fit(fin)
        y = np.asarray(jn.johnson_transform(x, fit), float)
    except (stats.StatsError, ValueError) as e:
        raise InputError(f"Johnson 变换失败：{e}")
    if np.any(np.isfinite(x) & ~np.isfinite(y)):
        raise InputError("有数据超出所选 Johnson 族的定义域，无法变换")
    prm = fit["params"]
    info = {"kind": "johnson", "family": fit["family"], "gamma": prm["gamma"], "eta": prm["eta"],
            "lambda": prm["lambda"], "epsilon": prm["epsilon"], "p_after": fit["p"], "ok": fit["ok"],
            "p_before": (fit.get("original") or {}).get("p")}
    return y, info


# ------------------------------------------------------------------ 一次计算（一个阶段）
class _Ctx:
    def __init__(self, req: Dict[str, Any]):
        self.req = req
        self.chart = req.get("chart")
        if not isinstance(self.chart, str) or self.chart not in cc.CHARTS:
            raise InputError("请选择控制图类型")
        self.ds = _dataset(req)
        self.rules = _rules(req) if self.chart not in ("run", "pareto") else None
        self.rule_arg = ({"tests": self.rules["tests"], "params": self.rules["params"],
                          "preset": self.rules["name"] if self.rules["name"] != "custom" else None} if self.rules else None)
        sub_charts = SUBGROUPED | {"xbar_r", "xbar_s"}
        unit = "子组" if self.chart in sub_charts else "点"
        self.phase1 = None
        if req.get("phase1") not in (None, ""):     # 0 也是填了：按下限 2 报错（g2-07），不当成没填
            self.phase1 = _num(req, "phase1", None, 2, cc.MAX_POINTS, int, label="用于估计控制限的点数（子组数）")
        known = req.get("limits_from", "auto")
        if known not in ("auto", "estimate", "known"):
            raise InputError("控制限依据须为 estimate（从数据估计）或 known（给定参数）")
        self.known = known
        take = (lambda k: None) if known == "estimate" else (lambda k: _opt_float(req, k))
        self.mu, self.sigma, self.p0 = take("mu"), take("sigma"), take("p0")
        if self.sigma is not None and not self.sigma > 0:
            raise InputError("已知标准差须大于 0", field="sigma")
        if known == "known" and self.chart in ("imr", "mr", "xbar_r", "xbar_s", "ewma", "cusum", "ma") and \
                self.mu is None and self.sigma is None:
            raise InputError("选了“给定参数”，请至少填写已知均值或已知标准差")
        if known == "known" and self.chart in ("p", "np", "u", "c", "laney_p", "laney_u", "g") and self.p0 is None:
            raise InputError("选了“给定参数”，请填写已知的不合格品率 / 平均缺陷数 / 事件概率", field="p0")
        # 已知参数的范围：不合格品率、事件概率在 0 和 1 之间，平均缺陷数大于 0（g2-05 / g2-09：以前报“平均不合格品率为 0 或 1”）
        if self.p0 is not None and self.chart in ("p", "np", "laney_p", "g") and not 0 < self.p0 < 1:
            raise InputError(("已知事件概率" if self.chart == "g" else "已知不合格品率 p₀") + "须在 0 和 1 之间（不含 0 和 1）", field="p0")
        if self.p0 is not None and self.chart in ("u", "c", "laney_u") and not self.p0 > 0:
            raise InputError("已知平均缺陷数须大于 0", field="p0")
        self.partial = req.get("partial", "drop")
        if self.partial not in ("drop", "include"):
            raise InputError("不完整子组的处理须为 drop 或 include")
        self.missing = req.get("missing") or "break"     # 单值数据的缺失值：break 在缺失处断开（默认）/ connect 跨缺失连接
        if self.missing not in ("break", "connect"):
            raise InputError("缺失值处理须为 break（在缺失处断开）或 connect（跨缺失连接）")
        self.method = req.get("method", "auto")
        if self.method not in ("auto", "rbar", "sbar", "pooled"):
            raise InputError("标准差估计方法须为 auto、rbar、sbar 或 pooled")
        n_rows = len(next(iter(self.ds.columns.values()))) if self.ds.columns else 0
        self.n_rows = n_rows
        # 只画一段行（第 row_from 到第 row_to 行，从 1 数）：数据比一张图能画的点多时用
        self.row_range = None
        if req.get("row_from") not in (None, "") or req.get("row_to") not in (None, ""):
            a = _num(req, "row_from", 1, 1, max(1, n_rows), int, label="从第几行") if req.get("row_from") not in (None, "") else 1
            b = _num(req, "row_to", n_rows, 1, max(1, n_rows), int, label="到第几行") if req.get("row_to") not in (None, "") else n_rows
            if b < a:
                raise InputError(f"“到第几行”（{b}）不能小于“从第几行”（{a}）", field="row_to")
            if (a, b) != (1, n_rows):
                self.row_range = (a - 1, b)
        # 数据列
        self.x = None
        self.transform = None
        if self.chart in VARIABLE or self.chart in ("t", "g", "zmr") or self.chart in ("p", "np", "u", "c", "laney_p",
                                                                                      "laney_u", "run"):
            lbl = "计数列" if self.chart in ("p", "np", "u", "c", "laney_p", "laney_u") else "数据列"
            self.x = _col(self.ds, req.get("column"), lbl)
        if self.chart in VARIABLE and req.get("transform") not in (None, "", "none"):
            lam = _opt_float(req, "lambda")
            if lam is not None and not -5 <= lam <= 5:
                raise InputError("λ 须在 −5 到 5 之间", field="lambda")
            self.x, self.transform = _transform(self.x, req.get("transform"), lam)
        if self.chart in ("t2", "gv"):
            cols = req.get("columns")
            if not isinstance(cols, list) or not 2 <= len(cols) <= 10 or not all(isinstance(c, str) for c in cols):
                raise InputError("请选择 2–10 个变量列")
            if len(set(cols)) != len(cols):
                raise InputError("变量列不能重复")
            self.cols = cols
            self.X = np.column_stack([_col(self.ds, c, "变量列") for c in cols])
        # 子组
        self.groups = None
        self.size = None
        if self.chart in SUBGROUPED or (self.chart in OPT_SUBGROUP and (req.get("by") or req.get("size"))):
            if req.get("by"):
                self.groups = _labels(self.ds, req["by"], "子组列")
            elif self.chart in OPT_SUBGROUP and req.get("size") in (None, "", 1, "1"):
                pass
            else:
                self.size = _num(req, "size", 5, 2, 1000, int, label="子组大小")
        self.lab = None
        if req.get("label"):
            self.lab = [("" if v is None else v) for v in _labels(self.ds, req["label"], "标签列")]
        elif self.row_range:          # 只画一段时横轴写原来的行号（第 5001 行就标 5001），不从 1 重新数
            self.lab = list(range(1, n_rows + 1))
        if self.chart in ("p", "np", "u", "c", "laney_p", "laney_u"):
            if req.get("size_column"):
                self.sizes = _col(self.ds, req["size_column"], "样本量列")
            elif self.chart == "c":
                self.sizes = None
            else:
                # P / NP 图的样本量是件数，须为整数（g2-09：2.5 以前报“不合格品数不能大于样本量”）；U 图的检验单位数可以是小数
                v = _num(req, "size", 0, 1, 1e9, int if self.chart in ("p", "np", "laney_p") else float,
                         label="样本量（检验单位数）" if self.chart in ("u", "laney_u") else "样本量")
                if not v:
                    raise InputError("请填写样本量，或选择一列样本量")
                self.sizes = float(v)
        if self.chart in ("g", "t") and req.get("event_input") == "stamps":
            # 列里是事件发生的时刻（或累计机会数）：相邻两次相减得到间隔
            x = self.x[np.isfinite(self.x)]
            if x.size < 4:
                raise InputError("至少需要 4 次事件")
            dx = np.diff(x)
            if np.any(dx < 0):
                raise InputError("事件时刻须按先后顺序排列（不能减小）")
            if self.chart == "g":
                # G 图的量是“两次事件之间没有发生事件的机会数”（几何分布，从 0 起）：
                # 相邻两次事件的机会序号相减得到间隔 Y，中间没有事件的机会数 X = Y − 1
                if np.any(dx < 1) or np.any(np.abs(dx - np.round(dx)) > 1e-9):
                    raise InputError("G 图按事件所在的机会序号相减：序号须为整数且严格递增"
                                     "（同一个机会不能记两次事件）")
                dx = dx - 1
            self.x = np.concatenate([[np.nan], dx])
        self.annotations = annotations(req.get("annotations"))

    def unit(self) -> str:
        sub = self.chart in SUBGROUPED or (self.chart in OPT_SUBGROUP and (self.groups is not None or self.size))
        return "子组" if sub else "点"

    def compute(self, rows: np.ndarray, exclude: Sequence[int], phase1: Optional[int]) -> Dict[str, Any]:
        c, req = self.chart, self.req
        sl = lambda a: None if a is None else ([a[i] for i in rows] if isinstance(a, list) else np.asarray(a)[rows])
        x, groups, lab = sl(self.x), sl(self.groups), sl(self.lab)
        ra = self.rule_arg
        ex = list(exclude)
        if c in ("imr", "mr"):
            return cc.individuals(x, ra, phase1, self.mu, self.sigma, labels=lab, mr_only=c == "mr", exclude=ex,
                                  missing=self.missing)
        if c in ("xbar_r", "xbar_s"):
            if self.size is None and groups is None:
                raise InputError("请指定子组")
            return cc.xbar_chart(x, groups, self.size, "r" if c == "xbar_r" else "s", ra, phase1, self.mu, self.sigma,
                                 self.method, exclude=ex, partial=self.partial)
        if c == "zmr":
            if not req.get("by"):
                raise InputError("Z-MR 图需要一列品种（零件）标签")
            if ex:
                raise InputError("Z-MR 图不支持剔除点")
            return cc.zmr(x, sl(_labels(self.ds, req["by"], "品种列")), ra, req.get("sigma_by", "part"))
        if c in ("p", "np", "u", "c", "laney_p", "laney_u"):
            sizes = 1.0 if self.sizes is None else (self.sizes if isinstance(self.sizes, float) else sl(self.sizes))
            return cc.attribute(c, x, sizes, ra, phase1, self.p0, labels=lab, exclude=ex)
        if c == "run":
            return cc.run_chart(x, labels=lab)
        if c == "ewma":
            return cx.ewma_chart(x, groups, self.size, _num(req, "lam", 0.2, 0.01, 1.0), _num(req, "L", 3.0, 0.5, 6.0),
                                 phase1, self.mu, self.sigma, self.method, ex, lab, self.partial, missing=self.missing)
        if c == "cusum":
            return cx.cusum_chart(x, groups, self.size, _num(req, "k", 0.5, 0.0, 3.0), _num(req, "h", 4.0, 0.5, 20.0),
                                  _num(req, "fir", 0.0, 0.0, 1.0), phase1, self.mu, self.sigma, self.method, ex, lab,
                                  self.partial, missing=self.missing)
        if c == "ma":
            return cx.ma_chart(x, groups, self.size, _num(req, "span", 3, 2, 50, int), phase1, self.mu, self.sigma,
                               self.method, ex, lab, self.partial, missing=self.missing)
        if c in ("imr_r", "imr_s"):
            return cx.between_within(x, groups, self.size, "r" if c == "imr_r" else "s", ra, phase1, self.mu,
                                     self.method, ex, self.partial)
        if c in ("t2", "gv"):
            return cx.multivariate_subgroups(self.X[rows], self.cols, groups, self.size,
                                             _num(req, "alpha", cx.ALPHA3, 1e-6, 0.2), phase1, ex,
                                             ("t2", "gv") if req.get("both") else ((c,)))
        if c == "g":
            meth = req.get("g_limits", "prob")
            return cx.g_chart(x, meth, ra, phase1, self.p0, ex, lab)
        if c == "t":
            return cx.t_chart(x, req.get("t_dist", "weibull"), ra, phase1, self.mu, ex, lab)
        if c in ("np_sign", "np_wilcoxon"):
            return cx.nonparametric_chart(x, groups, self.size, "sign" if c == "np_sign" else "wilcoxon",
                                          _opt_float(req, "theta0"), _num(req, "alpha", cx.ALPHA3, 1e-6, 0.2), phase1,
                                          ex, self.partial)
        raise InputError("不支持的控制图")


# ------------------------------------------------------------------ 分阶段
def _segments(stage: List[Any]) -> List[Dict[str, Any]]:
    """stage 列每变一次值开始一个新阶段；空值沿用上一个阶段。"""
    segs: List[Dict[str, Any]] = []
    cur = None
    for i, v in enumerate(stage):
        if v is None:
            if segs:
                segs[-1]["rows"].append(i)
            continue
        if not segs or v != cur:
            segs.append({"name": str(v), "rows": []})
            cur = v
        segs[-1]["rows"].append(i)
    return segs


def _merge(parts: List[Dict[str, Any]]) -> Dict[str, Any]:
    first = parts[0]["out"]
    out = {k: v for k, v in first.items() if k not in ("panels", "estimates")}
    panels = []
    for j, p0 in enumerate(first["panels"]):
        acc = {k: v for k, v in p0.items()}
        for key in ("y", "cl", "ucl", "lcl", "x", "y2", "raw"):
            if key in p0:
                acc[key] = []
        acc.update(flagged=[], violations={}, excluded=[], n_flagged=0, first_flag=None, stages=[], phase1=None)
        acc.pop("gaps", None)
        for k in ("shifts", "contributions"):
            if k in p0:
                acc[k] = []
        off = 0
        for part in parts:
            p = part["out"]["panels"][j]
            n = len(p["y"])
            for key in ("y", "cl", "ucl", "lcl", "x", "y2", "raw"):
                if key in acc and key in p:
                    acc[key].extend(p[key])
            for f in p["flagged"]:
                acc["flagged"].append(dict(f, i=f["i"] + off))
            for t, ii in p["violations"].items():
                acc["violations"].setdefault(t, []).extend(i + off for i in ii)
            acc["excluded"].extend(i + off for i in p.get("excluded", []))
            for k in ("shifts", "contributions"):
                if k in acc:
                    acc[k].extend(dict(e, i=e["i"] + off) for e in p.get(k, []))
            if p.get("gaps"):
                acc.setdefault("gaps", []).extend(i + off for i in p["gaps"])
            last = lambda a: next((v for v in reversed(a) if v is not None), None)
            acc["stages"].append({"name": part["name"], "start": off, "end": off + n - 1,
                                  "cl": last(p["cl"]), "ucl": last(p["ucl"]), "lcl": last(p["lcl"])})
            off += n
        acc["n_flagged"] = len(acc["flagged"])
        acc["first_flag"] = acc["flagged"][0]["i"] if acc["flagged"] else None
        fin = [v for v in acc["ucl"] if v is not None]
        acc["constant_limits"] = bool(fin) and max(fin) - min(fin) <= 1e-9 * max(1.0, abs(max(fin)))
        # 各阶段的 σ 相同才有统一的 1σ、2σ 区
        zs = [part["out"]["panels"][j].get("zone_sigma") for part in parts]
        acc["zone_sigma"] = zs[0] if zs and zs[0] is not None and all(
            z is not None and abs(z - zs[0]) <= 1e-9 * max(1.0, abs(zs[0])) for z in zs) else None
        panels.append(acc)
    out["panels"] = panels
    est = dict(parts[-1]["out"]["estimates"])
    for k in ("n_points", "n_excluded"):
        if all(k in p["out"]["estimates"] for p in parts):
            est[k] = sum(p["out"]["estimates"][k] for p in parts)
    if "n_subgroups" in est:
        est["n_subgroups"] = sum(p["out"]["estimates"].get("n_subgroups", 0) for p in parts)
    est["n_stages"] = len(parts)
    est["phase1"] = None
    out["estimates"] = est
    out["stages"] = [{"name": p["name"], "n": len(p["out"]["panels"][0]["y"]), "estimates": p["out"]["estimates"]}
                     for p in parts]
    miss = [p["out"]["missing"] for p in parts if p["out"].get("missing")]
    if miss:
        nm = sum(m["n"] for m in miss)
        note = cc.missing_note(nm, miss[0]["mode"])
        out["missing"] = {"n": nm, "mode": miss[0]["mode"], "note": note}
        out["notes"] = [note["zh"]]
    infos = [p["out"].get("subgroups") for p in parts if p["out"].get("subgroups")]
    if infos:
        out["subgroups"] = {"dropped": [d for i in infos for d in i.get("dropped", [])],
                            "partial": infos[0].get("partial")}
        lp = [i["last_partial"] for i in infos if i.get("last_partial")]
        if lp:
            out["subgroups"]["last_partial"] = lp[-1]
    return out


def _too_many(ctx: _Ctx, e: Exception) -> Optional[InputError]:
    """控制图点数超过上限：不悄悄截断，说清楚有多少、能画多少、怎么只画一段。"""
    m = re.match(r"点数太多（(\d+)）", str(e))
    if not m:
        return None
    n, cap = int(m.group(1)), cc.MAX_POINTS
    lo, hi = ctx.row_range if ctx.row_range else (0, ctx.n_rows)
    if ctx.unit() == "子组":
        return InputError(f"选的行里有 {n} 个子组，一张控制图最多画 {cap} 个点（每个子组一个点）。请在“只画这几行”里只取一段行，"
                          f"或者把子组设大一些。", field="row_from")
    a = max(lo + 1, hi - cap + 1)
    return InputError(f"选的行里有 {n} 个点，一张控制图最多画 {cap} 个点，没有替你截掉一部分。请在“只画这几行”里填要画的一段"
                      f"（例如第 {a} 到第 {hi} 行，就是最近的 {hi - a + 1} 个点），或者改用 X̄-R / X̄-S 图（每个子组算一个点）。",
                      field="row_from")


def _base_rows(ctx: _Ctx) -> np.ndarray:
    return np.arange(*ctx.row_range) if ctx.row_range else np.arange(ctx.n_rows)


def _stats_field(ctx: _Ctx, e: Exception) -> Optional[str]:
    """计算里报的错对应哪个框（网页把红字贴到那个框旁）：剔除太多 → 剔除的点；不合格品数大于样本量 → 样本量（或样本量列）。"""
    msg = str(e)
    if "剔除之后" in msg:
        return "exclude"
    if "不合格品数不能大于样本量" in msg:
        return "size_column" if ctx.req.get("size_column") else "size"
    return getattr(e, "field", None)


def _check_exclude_range(excl0: List[int], out: Dict[str, Any], unit: str) -> None:
    """剔除的点超出图上的点数：报错，不悄悄忽略（以前填 999 照样画图，像是剔除了一个点）。"""
    try:
        n = len(out["panels"][0]["y"])
    except (KeyError, IndexError, TypeError):
        return
    bad = [i + 1 for i in excl0 if i >= n]
    if bad:
        shown = "、".join(str(b) for b in bad[:5]) + ("……" if len(bad) > 5 else "")
        raise InputError(f"剔除的点 {shown} 超出范围：图上共 {n} 个{unit}，序号须在 1–{n} 之间（从 1 数）", field="exclude")


def _run(ctx: _Ctx, exclude0: List[int]) -> Dict[str, Any]:
    """exclude0：剔除的点（从 0 数，按画图顺序，跨阶段连续编号）。"""
    if not ctx.req.get("stage"):
        try:
            return ctx.compute(_base_rows(ctx), exclude0, ctx.phase1)
        except stats.StatsError as e:
            raise _too_many(ctx, e) or InputError(str(e), field=_stats_field(ctx, e))
    if ctx.chart in ("run", "pareto", "zmr"):
        raise InputError("运行图、帕累托图和 Z-MR 图不支持分阶段")
    if ctx.phase1:
        raise InputError("分阶段时每个阶段各自估计控制限，请不要再填“用前几个点估计控制限”")
    segs = _segments(_labels(ctx.ds, ctx.req["stage"], "阶段列"))
    if ctx.row_range:
        lo, hi = ctx.row_range
        segs = [dict(s, rows=[i for i in s["rows"] if lo <= i < hi]) for s in segs]
        segs = [s for s in segs if s["rows"]]
    if not segs:
        raise InputError("阶段列是空的")
    if len(segs) > 50:
        raise InputError("阶段太多（超过 50 个）：阶段列的值每变一次就开始一个新阶段，请检查是否选错了列")
    parts = []
    off = 0
    for s in segs:
        rows = np.array(s["rows"])
        try:
            first = ctx.compute(rows, [], None)
            n = len(first["panels"][0]["y"])
            loc = [i - off for i in exclude0 if off <= i < off + n]
            out = ctx.compute(rows, loc, None) if loc else first
        except stats.StatsError as e:
            raise _too_many(ctx, e) or InputError(f"阶段「{s['name']}」：{e}", field=_stats_field(ctx, e))
        parts.append({"name": s["name"], "out": out})
        off += n
    return _merge(parts)


# ------------------------------------------------------------------ 接口
def _limits_summary(out: Dict[str, Any]) -> List[Dict[str, Any]]:
    res = []
    for p in out.get("panels", []):
        last = lambda a: next((v for v in reversed(a) if v is not None), None)
        res.append({"panel": p["key"], "cl": last(p["cl"]), "ucl": last(p["ucl"]), "lcl": last(p["lcl"])})
    return res


def _signals(out: Dict[str, Any], phase1: Optional[int], which: str, already: set) -> List[int]:
    """自动剔除时要剔除的点：第一阶段里触发规则（which = 1：只看规则 1；all：所选全部规则）的点。"""
    pts = set()
    for p in out.get("panels", []):
        for f in p["flagged"]:
            if phase1 and f["i"] >= phase1:
                continue
            if which == "1" and 1 not in f["tests"]:
                continue
            if f["i"] not in already:
                pts.add(f["i"])
    return sorted(pts)


def _all_given(ctx: "_Ctx") -> bool:
    """控制限需要的参数是否全部由用户给定（这时不从数据估计任何量）。"""
    c = ctx.chart
    if c in ("imr", "mr", "xbar_r", "xbar_s", "ewma", "cusum", "ma"):
        return ctx.mu is not None and ctx.sigma is not None
    if c in ("p", "np", "u", "c", "laney_p", "laney_u"):
        return ctx.p0 is not None and c not in ("laney_p", "laney_u")   # Laney 的 σz 总是从数据估计
    if c == "g":
        return ctx.p0 is not None
    if c == "t":
        return ctx.req.get("t_dist", "weibull") == "exponential" and ctx.mu is not None
    if c in ("np_sign", "np_wilcoxon"):
        return _opt_float(ctx.req, "theta0") is not None
    return False


def control_chart(req: Dict[str, Any]) -> Dict[str, Any]:
    chart = req.get("chart")
    if chart == "pareto":
        return _pareto(req)
    ctx = _Ctx(req)
    phase1_ignored = None
    if ctx.phase1 and _all_given(ctx):
        # 全部参数都给定时控制限不从数据估计：没有第一阶段，整张图都是第二阶段（监控）
        phase1_ignored, ctx.phase1 = ctx.phase1, None
    excl = [i - 1 for i in parse_points(req.get("exclude"))]
    if excl and chart not in EXCLUDABLE:
        raise InputError("这种图不支持剔除点")
    rounds_wanted = _num(req, "auto_exclude", 0, 0, 20, int)
    which = req.get("auto_rules", "1")
    if which not in ("1", "all"):
        raise InputError("自动剔除的依据须为 1（只看超出控制限）或 all（所选全部规则）")
    out = _run(ctx, excl)
    _check_exclude_range(excl, out, ctx.unit())
    rounds = []
    if rounds_wanted:
        if chart not in EXCLUDABLE:
            raise InputError("这种图不支持剔除点")
        rounds.append({"round": 0, "excluded_new": [], "n_excluded": len(excl), "limits": _limits_summary(out)})
        cur = set(excl)
        for k in range(1, rounds_wanted + 1):
            new = _signals(out, ctx.phase1, which, cur)
            if not new:
                break
            cur |= set(new)
            labels = out["panels"][0]["x"]
            try:
                out = _run(ctx, sorted(cur))
            except InputError as e:
                rounds.append({"round": k, "excluded_new": [labels[i] for i in new], "error": str(e)})
                break
            rounds.append({"round": k, "excluded_new": [labels[i] for i in new], "excluded_new_idx": new,
                           "n_excluded": len(cur), "limits": _limits_summary(out)})
        excl = sorted(cur)
    out["chart"] = chart
    out["chart_name"] = {"zh": cc.CHARTS[chart]["zh"], "en": cc.CHARTS[chart]["en"]}
    if ctx.rules:
        out["rules_set"] = ctx.rules["name"] if ctx.rules["name"] != "custom" else None
        out["rules"] = {"tests": ctx.rules["tests"], "name": ctx.rules["name"],
                        "params": RR.nondefault(ctx.rules["params"], ctx.rules["tests"],
                                                ctx.rules["name"] if ctx.rules["name"] != "custom" else None)}
        loc = [p for p in out.get("panels", []) if p["key"] in LOCATION_KEYS]
        if loc:
            try:
                a = RR.in_control_arl(loc[0]["tests"] if loc else ctx.rules["tests"], ctx.rules["params"])
                out["arl0"] = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in a.items()}
                out["arl0"]["panel"] = loc[0]["key"] if loc else None
            except stats.StatsError:
                pass
    out["excluded_points"] = [i + 1 for i in excl]
    if rounds:
        out["rounds"] = rounds
    if ctx.transform:
        out["transform"] = ctx.transform
    out["limits_from"] = "known" if any(v is not None for v in (ctx.mu, ctx.sigma, ctx.p0)) else "estimate"
    out["params_given"] = "all" if _all_given(ctx) else ("partial" if out["limits_from"] == "known" else "none")
    if phase1_ignored:
        out["phase1_ignored"] = phase1_ignored
    n_units = len((out.get("panels") or [{}])[0].get("x") or [])
    if ctx.phase1 and n_units and ctx.phase1 >= n_units:
        # “用前几个点估计控制限”填了全部点数：全部用来估计控制限，没有第二阶段（和案例分析页同一个有效范围 2–N）
        out["phase1_all"] = int(ctx.phase1)
    if ctx.row_range:
        out["row_range"] = {"from": ctx.row_range[0] + 1, "to": ctx.row_range[1], "of": ctx.n_rows}
    out["annotations"] = ctx.annotations
    out["axis"] = {"x": _x_title(req, chart), "unit": ctx.unit()}
    keys = ("column", "columns", "by", "size", "size_column", "count_column", "phase1", "mu", "sigma", "p0", "rules",
            "rule_params", "method", "stage", "exclude", "auto_exclude", "auto_rules", "transform", "lambda", "partial",
            "limits_from", "lam", "L", "k", "h", "fir", "span", "g_limits", "t_dist", "event_input", "theta0", "alpha",
            "label", "sigma_by", "row_from", "row_to")
    out["input"] = {k: req.get(k) for k in keys if req.get(k) not in (None, "", [])}
    out["input"]["dataset"] = ctx.ds.name
    out["interpretation"] = interpret.control_chart(out)
    return out


def _x_title(req: Dict[str, Any], chart: str) -> Dict[str, str]:
    if req.get("label") and chart not in SUBGROUPED and chart not in ("xbar_r", "xbar_s"):
        return {"zh": str(req["label"]), "en": str(req["label"])}
    if chart in SUBGROUPED or req.get("by") or (chart in OPT_SUBGROUP and req.get("size") not in (None, "", 1, "1")):
        return {"zh": f"子组（{req['by']}）" if req.get("by") else "子组序号", "en": f"Subgroup ({req['by']})" if req.get("by") else "Subgroup"}
    if chart in ("g", "t"):
        return {"zh": "事件序号", "en": "Event number"}
    if chart in ("p", "np", "u", "c", "laney_p", "laney_u"):
        return {"zh": "样本（批）序号", "en": "Sample"}
    return {"zh": "观测序号", "en": "Observation"}


def _pareto(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _dataset(req)
    col = req.get("column")
    if not isinstance(col, str) or col not in ds.columns:
        raise InputError("请选择类别列")
    counts = None
    if req.get("count_column"):
        counts = list(_col(ds, req["count_column"], "频数列"))
    try:
        out = cc.pareto(ds.text(col), counts, _num(req, "other_after", 0.95, 0.5, 1.0))
    except stats.StatsError as e:
        raise InputError(str(e))
    out["chart"] = "pareto"
    out["chart_name"] = {"zh": cc.CHARTS["pareto"]["zh"], "en": cc.CHARTS["pareto"]["en"]}
    out["rules_set"] = None
    out["input"] = {k: req.get(k) for k in ("column", "count_column", "other_after") if req.get(k) not in (None, "")}
    out["input"]["dataset"] = ds.name
    out["interpretation"] = interpret.control_chart(out)
    return out


def rules_arl(req: Dict[str, Any]) -> Dict[str, Any]:
    """所选判异规则组合（及参数）的在控 ARL₀：正态、参数已知、各点独立。"""
    r = _rules(req)
    reps = _num(req, "reps", 20000, 2000, 100000, int)
    try:
        a = RR.in_control_arl(r["tests"], r["params"], reps=reps)
    except stats.StatsError as e:
        raise InputError(str(e))
    a = {k: (round(v, 3) if isinstance(v, float) else v) for k, v in a.items()}
    a["rules"] = [{"t": t, "zh": RR.describe(t, r["params"][t])[0], "en": RR.describe(t, r["params"][t])[1]}
                  for t in r["tests"]]
    a["dispersion_rules"] = [t for t in r["tests"] if t in cc.DISPERSION_TESTS]
    return a


ROUTES = {"/api/stats/rules_arl": rules_arl}
