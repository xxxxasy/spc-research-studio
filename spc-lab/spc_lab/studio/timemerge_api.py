"""数据中心“按时间合并几份数据”的接口：从数据集里取时间列和数值列，交给 engine/timemerge.py 对齐，
结果存成一份新数据集（原来的几份一点不改），并返回报告（每份读了几行、几行时间读不出、几行在范围外、
时间倒退 / 重复 / 空档、读数长时间不变的提醒、合并后的行数和每列缺失率）。"""
from __future__ import annotations

import math
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from ..engine import timemerge as TM
from .api import InputError
from .store import STORE, DataError

MAX_INPUTS = 8
DEFAULT_STUCK_RUN = 10
UNIT_TEXT = {1.0: "秒", 60.0: "分钟", 3600.0: "小时", 86400.0: "天", 0.001: "毫秒"}
UNIT_TEXT_EN = {1.0: "s", 60.0: "min", 3600.0: "h", 86400.0: "days", 0.001: "ms"}
MODE_TEXT = {"bin": "按固定时间区间汇总", "asof": "对齐到第一份数据的时间", "exact": "只合并完全相同的时刻"}
MODE_TEXT_EN = {"bin": "fixed time bins", "asof": "aligned to the first dataset's times", "exact": "exact matching times only"}
AGG_EN = {"mean": "mean", "median": "median", "last": "last reading", "first": "first reading", "min": "minimum", "max": "maximum"}
MISSING_TEXT = {"keep": "保留缺失", "drop": "删去有缺失的行", "ffill": "向前填补"}


def _unit(v: Any, key: str, default: str = "s") -> float:
    u = str(v or default).strip()
    if u not in TM.UNIT_SECONDS:
        raise InputError(f"时间单位「{u}」不认识：可选 s（秒）、min（分钟）、h（小时）、d（天）", field=key)
    return TM.UNIT_SECONDS[u]


def _number(d: Dict[str, Any], key: str, default: float, what: str, lo: Optional[float] = None,
            integer: bool = False, field: Optional[str] = None) -> float:
    v = d.get(key, default)
    if v is None or v == "":
        v = default
    try:
        if isinstance(v, bool):
            raise ValueError
        x = float(v)
    except (TypeError, ValueError):
        raise InputError(f"{what}须为{'整数' if integer else '数字'}", field=field or key) from None
    if not math.isfinite(x) or (integer and not x.is_integer()):
        raise InputError(f"{what}须为{'整数' if integer else '数字'}", field=field or key)
    if lo is not None and x < lo:
        raise InputError(f"{what}不能小于 {lo:g}", field=field or key)
    return x


def _tz(v: Any, what: str, field: str):
    try:
        return TM.parse_tz(v, what)
    except TM.MergeError as e:
        raise InputError(str(e), field=field) from None


def _short(name: str, n: int = 24) -> str:
    return name if len(name) <= n else name[: n - 1] + "…"


def _en_warning(w: Dict[str, Any]) -> str:
    a, b = (w.get("rows") or [0, 0])[:2]
    k = w.get("kind")
    if k == "backwards":
        return (f"Rows {a}–{b}: time goes back by {_dur_en(w.get('seconds', 0))}; the logger clock may have been reset. "
                f"Use a piecewise clock offset from row {b}.")
    if k == "duplicate":
        return f"Rows {a}–{b} share the same timestamp."
    if k == "gap":
        return f"Gap of {_dur_en(w.get('seconds', 0))} between rows {a} and {b}."
    if k == "stuck":
        return (f"Column “{w.get('column')}”, rows {a}–{b}: {w.get('length')} readings in a row are all {w.get('value'):g}; "
                "the sensor may be stuck.")
    return ""


def _dur_en(sec: float) -> str:
    a = abs(float(sec))
    if a < 120:
        return f"{a:g} s"
    if a < 7200:
        return f"{a / 60:.4g} min"
    if a < 172800:
        return f"{a / 3600:.4g} h"
    return f"{a / 86400:.4g} days"


def _read_input(k: int, spec: Any, stuck_run: int) -> Tuple[TM.Source, Dict[str, Any], Any]:
    """第 k 份输入（从 1 数）：取列、读时间、校正钟差、做检查。"""
    tag = f"第 {k} 份数据"
    if not isinstance(spec, dict):
        raise InputError(f"{tag}的设置格式不对，请刷新页面后再试", field="inputs")
    try:
        ds = STORE.get(spec.get("dataset"))
    except DataError as e:
        raise InputError(f"{tag}：{e}", field="inputs") from None
    tcol = spec.get("time_column")
    if not tcol:
        roles = ds.roles()
        tcol = next((c for c, r in roles.items() if r == "time"), None)
        if not tcol:
            raise InputError(f"{tag}「{ds.name}」：请选时间列（没有认出哪一列是时间）", field="time_column")
    if tcol not in ds.columns:
        raise InputError(f"{tag}「{ds.name}」里没有列「{tcol}」", field="time_column")
    cols = spec.get("columns")
    if cols in (None, "", []):
        cols = [c for c in ds.columns if c != tcol and ds.is_numeric(c)]
        if not cols:
            raise InputError(f"{tag}「{ds.name}」除了时间列没有数值列可以合并", field="columns")
    if not isinstance(cols, list) or len(cols) > 500:
        raise InputError(f"{tag}的数值列要写成列名的列表", field="columns")
    for c in cols:
        if c not in ds.columns:
            raise InputError(f"{tag}「{ds.name}」里没有列「{c}」", field="columns")
        if not ds.is_numeric(c):
            raise InputError(f"{tag}「{ds.name}」的列「{c}」不是数值列，不能合并（只合并数值列）", field="columns")
        if c == tcol:
            raise InputError(f"{tag}「{ds.name}」：时间列「{c}」不用再选作数值列", field="columns")
    tz = _tz(spec.get("tz") or "UTC", f"{tag}的时区", "tz")
    unit = str(spec.get("time_unit") or "auto")
    if unit not in TM.TIME_UNITS:
        raise InputError(f"{tag}的时间单位不认识：可选 文字时间、Unix 秒 / 毫秒、从起点算的秒 / 分钟 / 小时", field="time_unit")
    try:
        parsed = TM.parse_time_column(ds.columns[tcol], unit, tz, spec.get("start"), numeric=ds.is_numeric(tcol))
    except TM.MergeError as e:
        raise InputError(f"{tag}「{ds.name}」：{e}", field=e.field) from None
    fs = _unit(spec.get("fast_unit"), "fast_unit")
    fast = _number(spec, "fast_by", 0.0, f"{tag}的钟差") * fs
    changes = spec.get("changes") or []
    if not isinstance(changes, list) or len(changes) > 50:
        raise InputError(f"{tag}的分段钟差要写成列表（最多 50 段）", field="changes")
    ch2 = []
    for c in changes:
        if isinstance(c, dict):
            c = dict(c)
            try:
                c["fast_by"] = float(c.get("fast_by")) * fs
            except (TypeError, ValueError):
                pass
        ch2.append(c)
    try:
        t, segs = TM.apply_clock(parsed.t, fast, ch2, tz)
    except TM.MergeError as e:
        raise InputError(f"{tag}「{ds.name}」：{e}", field=e.field) from None
    pre, suf = str(spec.get("prefix") or "")[:40], str(spec.get("suffix") or "")[:40]
    values = OrderedDict((f"{pre}{c}{suf}", np.asarray(ds.columns[c], dtype=float)) for c in cols)
    scan = TM.scan_times(t)
    stuck: List[Dict[str, Any]] = []
    n_stuck = 0
    for c in cols:
        w, n = TM.scan_stuck(c, np.asarray(ds.columns[c], dtype=float), stuck_run)
        stuck += w
        n_stuck += n
    info = {"k": k, "dataset": ds.id, "name": ds.name, "time_column": tcol, "columns": list(cols), "tz": TM.tz_name(tz),
            "time_unit": unit, "rows_read": ds.rows, "rows_unparseable": parsed.bad, "bad_rows": parsed.bad_rows,
            "bad_examples": parsed.bad_examples, "own_zone": parsed.own_zone, "dst_ambiguous": parsed.dst_ambiguous,
            "fast_by_s": fast, "changes": segs, "relative": parsed.relative,
            "n_backwards": scan["n_backwards"], "n_duplicate": scan["n_duplicate"], "n_gaps": scan["n_gaps"],
            "n_stuck": n_stuck, "warnings": scan["backwards"] + scan["duplicates"] + scan["gaps"] + stuck}
    for w in info["warnings"]:
        w["text_en"] = _en_warning(w)
    return TM.Source(ds.name, t, values), info, (ds, tz)


def _unique_names(sources: List[TM.Source], time_name: str) -> List[Dict[str, str]]:
    """不同份数据里同名的列：后面的加“_第几份”（写进报告）。"""
    used = {time_name}
    renamed = []
    for k, s in enumerate(sources, 1):
        new: "OrderedDict[str, np.ndarray]" = OrderedDict()
        for name, v in s.columns.items():
            nm = name[:80]
            if nm in used:
                cand, j = f"{nm}_{k}", 2
                while cand in used:
                    cand, j = f"{nm}_{k}_{j}", j + 1
                renamed.append({"from": name, "to": cand, "k": k})
                nm = cand
            used.add(nm)
            new[nm] = v
        s.columns = new
    labels = set()
    for k, s in enumerate(sources, 1):
        lab = _short(s.label)
        if lab in labels:
            lab = f"{lab}（{k}）"
        labels.add(lab)
        s.label = lab
    return renamed


def time_merge(req: Dict[str, Any]) -> Dict[str, Any]:
    """按时间合并 2–8 份数据，生成新数据集。参数见 engine/timemerge.merge_sources 和网页“按时间合并几份数据”。"""
    inputs = req.get("inputs")
    if not isinstance(inputs, list) or not 2 <= len(inputs) <= MAX_INPUTS:
        raise InputError(f"请选 2–{MAX_INPUTS} 份数据来合并", field="inputs")
    stuck_run = int(_number(req, "stuck_run", DEFAULT_STUCK_RUN, "“读数不变多少个算卡住”", lo=0, integer=True))
    read = [_read_input(k, spec, stuck_run) for k, spec in enumerate(inputs, 1)]
    sources = [r[0] for r in read]
    infos = [r[1] for r in read]
    rel = [i["relative"] for i in infos]
    if any(rel) and not all(rel):
        names = "、".join(f"「{i['name']}」" for i in infos if i["relative"])
        raise InputError(f"{names}是从起点算的相对时间，其余的是日期时间：请给相对时间的那几份填“起点时间”，才能放到同一条时间轴上",
                         field="start")
    relative = all(rel)
    tz_out = _tz(req.get("tz_out") or "UTC", "输出时区", "tz_out")
    en = req.get("lang") == "en"       # 英文界面：新加的列用英文名
    default_time = "time" if en else "时间"
    time_name = str(req.get("time_name") or default_time).strip()[:80] or default_time
    renamed = _unique_names(sources, time_name)

    mode = str(req.get("mode") or "bin")
    agg = str(req.get("agg") or "mean")
    missing = str(req.get("missing") or "keep")
    bin_s = _number(req, "bin", 1, "区间长度") * _unit(req.get("bin_unit"), "bin_unit", "min")
    if mode == "bin" and bin_s <= 0:
        raise InputError("区间长度须为正数", field="bin")
    tol_s = _number(req, "tolerance", 60, "容许的时间差", lo=0) * _unit(req.get("tolerance_unit"), "tolerance_unit", "s")
    min_count = int(_number(req, "min_count", 1, "每个区间至少几个读数", lo=1, integer=True))
    ffill_limit = int(_number(req, "ffill_limit", 1, "向前填补的行数", lo=1, integer=True))
    rng = str(req.get("range") or "all")
    if rng not in ("all", "overlap"):
        raise InputError("时间范围只能是 all（全部时间）或 overlap（各份都有数据的时段）", field="range")

    def when(key: str) -> Optional[float]:
        v = req.get(key)
        if v in (None, ""):
            return None
        if relative:
            return _number(req, key, 0, "时间范围（相对时间，单位小时）") * 3600.0
        s, _own, _odd = TM.parse_text_time(str(v), tz_out)
        if s is None:
            raise InputError(f"时间范围「{v}」读不出来：请写成 2026-01-03 08:00:00 这样（没写时区时按输出时区理解）", field=key)
        return s
    t_from, t_to = when("from"), when("to")
    origin = None
    if mode == "bin":
        if req.get("bin_origin") not in (None, ""):
            s0, _o, _d = TM.parse_text_time(str(req["bin_origin"]), tz_out)
            if s0 is None:
                raise InputError(f"区间起点「{req['bin_origin']}」读不出来", field="bin_origin")
            origin = s0
        elif not relative:
            firsts = [float(np.nanmin(s.t)) for s in sources if np.isfinite(s.t).any()]
            origin = TM.local_origin(tz_out, t_from if t_from is not None else min(firsts, default=0.0))
    try:
        times, cols, rep = TM.merge_sources(
            sources, mode, bin_seconds=bin_s, agg=agg, min_count=min_count, bin_origin=origin, tolerance=tol_s,
            direction=str(req.get("direction") or "nearest"), missing=missing, ffill_limit=ffill_limit,
            t_from=t_from, t_to=t_to, overlap=rng == "overlap",
            count_suffix=" valid readings" if en else "有效读数个数", lag_suffix=" lag (s)" if en else "时差（秒）")
    except TM.MergeError as e:
        raise InputError(str(e), field=e.field) from None

    out: "OrderedDict[str, Any]" = OrderedDict()
    if relative:
        out[{"时间": "时间（小时）", "time": "time (h)"}.get(time_name, time_name)] = times / 3600.0
    else:
        out[time_name] = TM.format_times(times, tz_out)
    out.update(cols)
    names = [i["name"] for i in infos]
    default_name = "合并：" + " + ".join(_short(n, 16) for n in names)
    settings = _settings_text(mode, rep, tz_out, relative, missing, ffill_limit)
    try:
        new = STORE.add(str(req.get("new_name") or default_name)[:80], out, "imported",
                        {"from": " + ".join(names), "op": "按时间合并", "op_note": settings[0], "op_note_en": settings[1]})
    except DataError as e:
        raise InputError(str(e)) from None

    for info, r in zip(infos, rep["inputs"]):
        info.update({k: v for k, v in r.items() if k != "label"})
        info["label"] = sources[info["k"] - 1].label
    lo, hi = rep["range"]
    report = {"mode": mode, "rows_out": rep["rows_out"], "inputs": infos, "renamed": renamed,
              "missing_rate": rep["missing_rate"], "value_columns": rep["value_columns"],
              "tz_out": TM.tz_name(tz_out), "relative": relative,
              "range": ([lo / 3600.0, hi / 3600.0] if relative else TM.format_times(np.array([lo, hi]), tz_out)),
              "settings": settings[0], "settings_en": settings[1]}
    for k in ("bins", "bin_seconds", "agg", "min_count", "tolerance", "direction", "filled", "dropped_rows"):
        if k in rep:
            report[k] = rep[k]
    if mode == "bin":
        report["bin_label"] = "时间列是每个区间的起点；区间含起点、不含终点" + ("" if relative else "，按输出时区的整点对齐")
        report["bin_label_en"] = ("The time column is the start of each bin; bins include their start and exclude their end"
                                  + ("" if relative else ", aligned to whole units in the output time zone"))
    note = f"合并成 {rep['rows_out']} 行（{settings[0]}）"
    note_en = f"{rep['rows_out']} rows ({settings[1]})"
    return {"dataset": new.info(), "datasets": STORE.list(), "report": report, "note": note, "note_en": note_en}


def _settings_text(mode: str, rep: Dict[str, Any], tz_out, relative: bool, missing: str, ffill_limit: int) -> Tuple[str, str]:
    if mode == "bin":
        b = rep["bin_seconds"]
        u = next((x for x in (86400.0, 3600.0, 60.0, 1.0) if b >= x and abs(b / x - round(b / x)) < 1e-9), 1.0)
        zh = f"每 {b / u:g} {UNIT_TEXT[u]}一个区间，取{TM.AGG_TEXT[rep['agg']]}"
        en = f"{b / u:g} {UNIT_TEXT_EN[u]} bins, {AGG_EN[rep['agg']]}"
        if rep.get("min_count", 1) > 1:
            zh += f"，少于 {rep['min_count']} 个读数的区间记为缺失"
            en += f", bins with fewer than {rep['min_count']} readings set to missing"
    elif mode == "asof":
        dz = {"nearest": "最近的", "backward": "不晚于它的最近", "forward": "不早于它的最近"}[rep["direction"]]
        de = {"nearest": "nearest", "backward": "latest earlier-or-equal", "forward": "earliest later-or-equal"}[rep["direction"]]
        zh = f"对齐到第一份数据的时间，其余各份取相差 {rep['tolerance']:g} 秒以内{dz}读数"
        en = f"aligned to the first dataset's times, {de} reading within {rep['tolerance']:g} s from the others"
    else:
        zh, en = MODE_TEXT["exact"], MODE_TEXT_EN["exact"]
    if missing == "drop":
        zh += "；删去有缺失的行"
        en += "; rows with missing values dropped"
    elif missing == "ffill":
        zh += f"；缺失值向前填补，连续最多 {ffill_limit} 行"
        en += f"; missing values forward-filled, at most {ffill_limit} in a row"
    if not relative:
        zh += f"；时间按 {TM.tz_name(tz_out)} 写"
        en += f"; times in {TM.tz_name(tz_out)}"
    return zh, en


ROUTES = {"/api/data/time_merge": time_merge}
