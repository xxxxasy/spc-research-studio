"""按时间合并几份数据（不同传感器、不同记录仪的时间戳不同步时，先对齐再画多元控制图）。

这里只有纯函数，不碰控制台的数据集仓库：输入是每份数据的时间列和数值列，输出是合并后的时间和各列，外加一份报告。
接口层（studio/timemerge_api.py）负责从数据集里取列、把结果存成新数据集。

时间的内部表示：从 1970-01-01T00:00:00Z 起算的秒数（float，读不出来的为 NaN）。
“相对时间”（从起点算的秒 / 分钟 / 小时）没给起点时，内部就是从 0 算的秒数，输出也写成相对时间。

约定（都写进报告，用户看得到）
- 钟差 fast_by：这台记录仪的钟比标准时间快多少秒（慢了为负）；校正时 真实时间 = 记录的时间 − fast_by。
- 分段钟差 changes：[{from_row 或 from_time, fast_by}]，从那一行（文件里的第几行，从 1 数）或那个记录时间起钟差换成新的值。
- 固定区间汇总：区间含起点、不含终点，时间列写的是区间起点；区间默认按输出时区的整点对齐。
- 时间倒退、重复时间戳、长时间空档、读数长时间不变（传感器卡住）只报告（行号从 1 数，按文件里的顺序），不自动修改。
"""
from __future__ import annotations

import math
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np


class MergeError(ValueError):
    """输入不合法（接口层转成给用户看的 InputError）。field 是出错的参数名。"""

    def __init__(self, msg: str, field: Optional[str] = None):
        super().__init__(msg)
        self.field = field


AGGS = ("mean", "median", "last", "first", "min", "max")
AGG_TEXT = {"mean": "平均值", "median": "中位数", "last": "最后一个读数", "first": "第一个读数", "min": "最小值", "max": "最大值"}
MODES = ("bin", "asof", "exact")
MISSING = ("keep", "drop", "ffill")
UNIT_SECONDS = {"s": 1.0, "sec": 1.0, "秒": 1.0, "min": 60.0, "分": 60.0, "分钟": 60.0, "h": 3600.0, "小时": 3600.0,
                "d": 86400.0, "天": 86400.0, "ms": 0.001, "毫秒": 0.001}
# 时间列的单位：auto 为文字时间（ISO、“年-月-日 时:分”等）；epoch_* 为 Unix 时间；elapsed_* 为从起点算的时长
TIME_UNITS = {"auto": None, "epoch_s": 1.0, "epoch_ms": 0.001, "elapsed_s": 1.0, "elapsed_min": 60.0, "elapsed_h": 3600.0}
TIME_UNIT_TEXT = {"auto": "文字时间", "epoch_s": "Unix 时间（秒）", "epoch_ms": "Unix 时间（毫秒）",
                  "elapsed_s": "从起点算的秒", "elapsed_min": "从起点算的分钟", "elapsed_h": "从起点算的小时"}
MAX_REPORTED = 20          # 每种提醒最多列出几处（总数另给）
MAX_OUT_ROWS = 1_000_000

_FIXED = re.compile(r"^(?:UTC|GMT)?\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?$", re.I)
_TIME_RE = re.compile(
    r"^\s*(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})"
    r"(?:(?:T|\s+)(\d{1,2}):(\d{2})(?::(\d{2})(?:[.,](\d{1,9}))?)?)?"
    r"\s*(Z|UTC|GMT|[+-]\d{2}:?\d{2}|[+-]\d{2})?\s*$", re.I)
_EPOCH0 = datetime(1970, 1, 1, tzinfo=timezone.utc)


# ====================================================================== 时区
def parse_tz(spec: Any, what: str = "时区") -> tzinfo:
    """"UTC"、"Z"、"+08:00"、"UTC+8"、"GMT-05:30"、"Asia/Shanghai"、"北京时间" → tzinfo。
    有名字的时区用标准库 zoneinfo（会按夏令时换算）；这台电脑没有时区数据库时，固定时差照样能用。"""
    s = str(spec if spec is not None else "").strip()
    if not s or s.upper() in ("UTC", "Z", "GMT", "UTC+0", "UTC-0", "+00:00", "-00:00"):
        return timezone.utc
    if s in ("北京时间", "中国标准时间"):
        return timezone(timedelta(hours=8), "+08:00")
    m = _FIXED.match(s)
    if m:
        h, mi = int(m.group(2)), int(m.group(3) or 0)
        if h > 14 or mi >= 60:
            raise MergeError(f"{what}「{s}」的时差不对：时差须在 −14:00 到 +14:00 之间")
        off = timedelta(hours=h, minutes=mi) * (1 if m.group(1) == "+" else -1)
        return timezone(off, _offset_text(off.total_seconds())) if off else timezone.utc
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(s)
    except Exception:   # noqa: BLE001 —— 没有这个名字、或者没有时区数据库（ZoneInfoNotFoundError、ValueError、ImportError）
        raise MergeError(f"认不出{what}「{s}」：请填 UTC、固定时差（例如 +08:00、-05:00），或地区时区名（例如 Asia/Shanghai）；"
                         "如果地区名填对了还认不出，是这台电脑没有时区数据库，请改填固定时差") from None


def _offset_text(sec: float) -> str:
    sign = "+" if sec >= 0 else "-"
    sec = abs(int(round(sec)))
    return f"{sign}{sec // 3600:02d}:{sec % 3600 // 60:02d}"


def tz_name(tz: tzinfo) -> str:
    if tz is timezone.utc:
        return "UTC"
    key = getattr(tz, "key", None)
    return str(key) if key else str(tz.tzname(None) or tz)


# ====================================================================== 读时间
@dataclass
class ParsedTimes:
    t: np.ndarray                 # 秒（NaN = 读不出来）
    bad: int = 0                  # 读不出来的个数
    bad_rows: List[int] = field(default_factory=list)      # 前几个读不出来的行号（从 1 数）
    bad_examples: List[str] = field(default_factory=list)
    own_zone: int = 0             # 自带时区的个数（按自带的时区算）
    dst_ambiguous: int = 0        # 夏令时切换处有歧义或不存在的本地时间个数（按切换前的时差算）
    relative: bool = False        # 相对时间（没有起点）


def _local_to_epoch(y: int, mo: int, d: int, h: int, mi: int, s: int, us: int, tz: tzinfo) -> Tuple[float, bool]:
    """本地时间 → 秒；第二个值为 True 表示这个本地时间在夏令时切换处有歧义或不存在。"""
    naive = datetime(y, mo, d, h, mi, s, us)
    if isinstance(tz, timezone):
        off = tz.utcoffset(None)
        return (naive - _EPOCH0.replace(tzinfo=None) - (off or timedelta(0))).total_seconds(), False
    a, b = naive.replace(tzinfo=tz, fold=0), naive.replace(tzinfo=tz, fold=1)
    odd = a.utcoffset() != b.utcoffset()
    return (a - _EPOCH0).total_seconds(), odd


def parse_text_time(text: str, tz: tzinfo) -> Tuple[Optional[float], bool, bool]:
    """一个文字时间 → (秒 或 None, 是否自带时区, 是否夏令时切换处有歧义)。"""
    m = _TIME_RE.match(text or "")
    if not m:
        return None, False, False
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    h, mi, s = int(m.group(4) or 0), int(m.group(5) or 0), int(m.group(6) or 0)
    frac = m.group(7) or ""
    us = int((frac + "000000")[:6]) if frac else 0
    zone = m.group(8)
    if s == 60:                     # 闰秒写法 23:59:60：按下一秒的开头算
        s, extra = 59, 1.0
    else:
        extra = 0.0
    try:
        if zone:
            z = zone.upper()
            ztz = timezone.utc if z in ("Z", "UTC", "GMT") else parse_tz(z if ":" in z or len(z) <= 3 else z[:3] + ":" + z[3:])
            v, _ = _local_to_epoch(y, mo, d, h, mi, s, us, ztz)
            return v + extra, True, False
        v, odd = _local_to_epoch(y, mo, d, h, mi, s, us, tz)
        return v + extra, False, odd
    except (ValueError, OverflowError, MergeError):
        return None, False, False


def parse_time_column(values: Sequence[Any], unit: str = "auto", tz: tzinfo = timezone.utc,
                      start: Optional[str] = None, numeric: bool = False) -> ParsedTimes:
    """一列时间 → 秒。unit 见 TIME_UNITS：auto 读文字时间；epoch_s / epoch_ms 读 Unix 时间；
    elapsed_* 读从起点算的时长（start 为起点的文字时间，按 tz 理解；不给 start 时为相对时间）。"""
    if unit not in TIME_UNITS:
        raise MergeError(f"不认识的时间单位「{unit}」", field="time_unit")
    n = len(values)
    out = np.full(n, np.nan)
    res = ParsedTimes(out)
    if unit == "auto":
        if numeric:
            raise MergeError("时间列是数字：请说明它的单位（Unix 时间的秒或毫秒，或者从起点算的秒 / 分钟 / 小时）",
                             field="time_unit")
        cache: Dict[str, Tuple[Optional[float], bool, bool]] = {}
        for i, v in enumerate(values):
            key = str(v)
            r = cache.get(key)
            if r is None:
                r = parse_text_time(key, tz)
                if len(cache) < 200_000:
                    cache[key] = r
            if r[0] is None:
                _bad(res, i, key)
                continue
            out[i] = r[0]
            res.own_zone += r[1]
            res.dst_ambiguous += r[2]
        return res
    scale = TIME_UNITS[unit] or 1.0
    nums = np.full(n, np.nan)
    for i, v in enumerate(values):
        try:
            f = float(v) if not isinstance(v, str) else (float(v.strip()) if v.strip() else math.nan)
        except (TypeError, ValueError):
            f = math.nan
        if math.isfinite(f):
            nums[i] = f
        else:
            _bad(res, i, "" if v is None else str(v))
    if unit.startswith("epoch"):
        out[:] = nums * scale
        if np.isfinite(out).any() and np.nanmax(np.abs(out)) > 1e11:
            raise MergeError("Unix 时间大得不合理（超过公元 5000 年）：单位是不是应该选“毫秒”？", field="time_unit")
        return res
    # 相对时间
    if start is not None and str(start).strip():
        s0, _own, _odd = parse_text_time(str(start).strip(), tz)
        if s0 is None:
            raise MergeError(f"起点时间「{start}」读不出来：请写成 2026-01-03 08:00:00 这样", field="start")
        out[:] = s0 + nums * scale
    else:
        out[:] = nums * scale
        res.relative = True
    return res


def _bad(res: ParsedTimes, i: int, text: str) -> None:
    res.bad += 1
    if len(res.bad_rows) < 5:
        res.bad_rows.append(i + 1)
        res.bad_examples.append(text[:40])


# ====================================================================== 钟差
def apply_clock(t: np.ndarray, fast_by: float = 0.0, changes: Sequence[Dict[str, Any]] = (),
                tz: tzinfo = timezone.utc) -> Tuple[np.ndarray, List[Dict[str, Any]]]:
    """真实时间 = 记录的时间 − 钟差。changes 里每一段从 from_row（文件里的行号，从 1 数）或 from_time
    （记录的时间不早于它的行，文字时间按 tz 理解）起用新的钟差 fast_by（秒）。返回校正后的时间和每段的说明。"""
    if not math.isfinite(float(fast_by)):
        raise MergeError("钟差须为数字", field="fast_by")
    n = t.size
    off = np.full(n, float(fast_by))
    segs: List[Dict[str, Any]] = []
    for j, c in enumerate(changes or []):
        if not isinstance(c, dict):
            raise MergeError(f"分段钟差的第 {j + 1} 段格式不对", field="changes")
        try:
            v = float(c.get("fast_by"))
        except (TypeError, ValueError):
            v = math.nan
        if not math.isfinite(v):
            raise MergeError(f"分段钟差的第 {j + 1} 段没有填钟差（数字）", field="changes")
        if c.get("from_row") not in (None, ""):
            try:
                r = int(float(c["from_row"]))
            except (TypeError, ValueError):
                raise MergeError(f"分段钟差的第 {j + 1} 段：行号须为整数", field="changes") from None
            if not 1 <= r <= n:
                raise MergeError(f"分段钟差的第 {j + 1} 段：行号须在 1–{n} 之间", field="changes")
            off[r - 1:] = v
            segs.append({"from_row": r, "fast_by": v})
        elif c.get("from_time") not in (None, ""):
            s0, _own, _odd = parse_text_time(str(c["from_time"]), tz)
            if s0 is None:
                raise MergeError(f"分段钟差的第 {j + 1} 段：时间「{c['from_time']}」读不出来", field="changes")
            sel = np.isfinite(t) & (t >= s0)
            off[sel] = v
            segs.append({"from_time": str(c["from_time"]), "fast_by": v, "rows": int(sel.sum())})
        else:
            raise MergeError(f"分段钟差的第 {j + 1} 段要写从第几行（from_row）或从哪个时间（from_time）起", field="changes")
    return t - off, segs


# ====================================================================== 检查（只报告，不修改）
def _ranges(rows: np.ndarray) -> List[Tuple[int, int]]:
    """一组行下标（从 0 数、升序）→ 连续的段 [(起, 止)]。"""
    out: List[Tuple[int, int]] = []
    if rows.size == 0:
        return out
    brk = np.flatnonzero(np.diff(rows) != 1)
    starts = np.r_[rows[0], rows[brk + 1]]
    ends = np.r_[rows[brk], rows[-1]]
    return [(int(a), int(b)) for a, b in zip(starts, ends)]


def _dur_text(sec: float) -> str:
    a = abs(sec)
    if a < 120:
        return f"{a:g} 秒"
    if a < 7200:
        return f"{a / 60:.4g} 分钟"
    if a < 172800:
        return f"{a / 3600:.4g} 小时"
    return f"{a / 86400:.4g} 天"


def scan_times(t: np.ndarray) -> Dict[str, Any]:
    """按文件里的顺序看时间：倒退、相邻重复、长时间空档；再数一共有几个时间戳重复（不相邻的也算）。
    t 里的 NaN（读不出来的行）跳过。行号从 1 数。"""
    idx = np.flatnonzero(np.isfinite(t))
    tt = t[idx]
    back: List[Dict[str, Any]] = []
    dup: List[Dict[str, Any]] = []
    gaps: List[Dict[str, Any]] = []
    n_back = n_gap = 0
    if tt.size >= 2:
        d = np.diff(tt)
        bi = np.flatnonzero(d < 0)
        n_back = int(bi.size)
        for k in bi[:MAX_REPORTED]:
            a, b = int(idx[k]) + 1, int(idx[k + 1]) + 1
            back.append({"kind": "backwards", "rows": [a, b], "seconds": float(-d[k]),
                         "text": f"第 {a}–{b} 行时间倒退了 {_dur_text(float(d[k]))}：可能是记录仪的钟被调过，"
                                 f"可以用“分段钟差”从第 {b} 行起改用新的钟差"})
        zi = np.flatnonzero(d == 0)
        for a0, b0 in _ranges(zi)[:MAX_REPORTED]:
            a, b = int(idx[a0]) + 1, int(idx[b0 + 1]) + 1
            dup.append({"kind": "duplicate", "rows": [a, b],
                        "text": f"第 {a}–{b} 行的时间戳相同（{b0 - a0 + 2} 行同一时刻）"})
        pos = d[d > 0]
        if pos.size >= 5:
            med = float(np.median(pos))
            thr = max(10 * med, med + 60)
            gi = np.flatnonzero(d > thr)
            n_gap = int(gi.size)
            for k in gi[:MAX_REPORTED]:
                a, b = int(idx[k]) + 1, int(idx[k + 1]) + 1
                gaps.append({"kind": "gap", "rows": [a, b], "seconds": float(d[k]),
                             "text": f"第 {a}–{b} 行之间空了 {_dur_text(float(d[k]))}（平时约 {_dur_text(med)} 一个读数）"})
    n_dup = int(tt.size - np.unique(tt).size)
    return {"backwards": back, "n_backwards": n_back, "duplicates": dup, "n_duplicate": n_dup,
            "gaps": gaps, "n_gaps": n_gap, "sorted": n_back == 0}


def scan_stuck(name: str, v: np.ndarray, min_run: int) -> Tuple[List[Dict[str, Any]], int]:
    """按文件里的顺序找同一个值连续出现至少 min_run 次的段（传感器可能卡住了）；缺失值打断连续。"""
    if min_run < 2 or v.size < min_run:
        return [], 0
    fin = np.isfinite(v)
    same = np.zeros(v.size, dtype=bool)          # same[i]：第 i 行与第 i-1 行相同
    same[1:] = fin[1:] & fin[:-1] & (v[1:] == v[:-1])
    out: List[Dict[str, Any]] = []
    total = 0
    for a0, b0 in _ranges(np.flatnonzero(same)):
        a, b = a0 - 1, b0        # 段从 a0 的前一行开始
        length = b - a + 1
        if length >= min_run:
            total += 1
            if len(out) < MAX_REPORTED:
                val = float(v[a])
                out.append({"kind": "stuck", "column": name, "rows": [a + 1, b + 1], "length": int(length), "value": val,
                            "text": f"列「{name}」第 {a + 1}–{b + 1} 行连续 {length} 个读数都是 {val:g}：传感器可能卡住了"})
    return out, total


# ====================================================================== 合并
@dataclass
class Source:
    """一份输入：校正后的时间（秒，按文件行序，NaN = 读不出）和要合并的数值列（输出列名 → 数组）。"""
    label: str
    t: np.ndarray
    columns: "OrderedDict[str, np.ndarray]"


def _floor_div(x: np.ndarray, b: float) -> np.ndarray:
    return np.floor(x / b + 1e-9).astype(np.int64)


def _agg_bins(idx: np.ndarray, v: np.ndarray, nb: int, how: str) -> np.ndarray:
    """按区间编号 idx（已按时间排好）把 v 汇总成长度 nb 的数组；只用有限值，区间里没有值为 NaN。"""
    out = np.full(nb, np.nan)
    m = np.isfinite(v)
    i, x = idx[m], v[m]
    if i.size == 0:
        return out
    cnt = np.bincount(i, minlength=nb)
    has = cnt > 0
    if how == "mean":
        s = np.bincount(i, weights=x, minlength=nb)
        out[has] = s[has] / cnt[has]
    elif how == "min":
        r = np.full(nb, np.inf)
        np.minimum.at(r, i, x)
        out[has] = r[has]
    elif how == "max":
        r = np.full(nb, -np.inf)
        np.maximum.at(r, i, x)
        out[has] = r[has]
    elif how == "first":
        u, first = np.unique(i, return_index=True)
        out[u] = x[first]
    elif how == "last":
        u, last = np.unique(i[::-1], return_index=True)
        out[u] = x[::-1][last]
    elif how == "median":
        order = np.argsort(i, kind="stable")
        i2, x2 = i[order], x[order]
        u, st = np.unique(i2, return_index=True)
        for k, (a, b) in enumerate(zip(st, np.r_[st[1:], i2.size])):
            out[u[k]] = float(np.median(x2[a:b]))
    else:
        raise MergeError(f"不认识的汇总方式「{how}」", field="agg")
    return out


def _free(cols: Dict[str, Any], name: str) -> str:
    """不和已有的列重名（重名时后面加“_”）。"""
    while name in cols:
        name += "_"
    return name


def _ffill(v: np.ndarray, limit: int) -> Tuple[np.ndarray, int]:
    """向前填补：缺失值用前面最近的有效值，连续缺失最多填 limit 个。返回新数组和填了几个。"""
    out = v.copy()
    last = math.nan
    run = 0
    filled = 0
    for k in range(out.size):
        if math.isfinite(out[k]):
            last, run = out[k], 0
        elif math.isfinite(last) and run < limit:
            out[k] = last
            run += 1
            filled += 1
        else:
            run += 1
    return out, filled


def merge_sources(sources: List[Source], mode: str = "bin", *, bin_seconds: float = 60.0, agg: str = "mean",
                  min_count: int = 1, bin_origin: Optional[float] = None, tolerance: float = 60.0,
                  direction: str = "nearest", missing: str = "keep", ffill_limit: int = 1,
                  t_from: Optional[float] = None, t_to: Optional[float] = None, overlap: bool = False,
                  count_suffix: str = "有效读数个数", lag_suffix: str = "时差（秒）"
                  ) -> Tuple[np.ndarray, "OrderedDict[str, np.ndarray]", Dict[str, Any]]:
    """把几份数据按时间合在一起。返回 (时间, 各列, 报告)；时间为秒（区间汇总时为区间起点），各列都是 float 数组。

    mode：bin 固定区间汇总（bin_seconds 秒一个区间，agg 汇总方式，每份数据另加“有效读数个数”列，读数少于
    min_count 的区间这份数据的各列记为缺失）；asof 对齐到第一份数据的时间（其余每份取 tolerance 秒以内最近的读数，
    direction 为 nearest 最近 / backward 不晚于 / forward 不早于，另加“时差”列）；exact 只合并完全相同的时刻（外连接）。
    missing：keep 保留缺失；drop 删去任一数值列缺失的行；ffill 向前填补，连续缺失最多填 ffill_limit 行（区间）。
    t_from / t_to 为时间范围（秒，含两端）；overlap=True 时只取各份数据都覆盖到的时间段。"""
    if mode not in MODES:
        raise MergeError("合并方式只能是：按固定时间区间汇总（bin）、对齐到第一份数据的时间（asof）、只合并相同时刻（exact）",
                         field="mode")
    if missing not in MISSING:
        raise MergeError("缺失值处理只能是 keep（保留）、drop（删去有缺失的行）或 ffill（向前填补）", field="missing")
    if not 2 <= len(sources) <= 8:
        raise MergeError("请选 2–8 份数据来合并")
    rep: Dict[str, Any] = {"mode": mode, "inputs": [], "notes": []}
    spans = []
    for s in sources:
        f = s.t[np.isfinite(s.t)]
        if f.size == 0:
            raise MergeError(f"「{s.label}」的时间列一个也读不出来：请检查时间列和它的格式、单位")
        spans.append((float(f.min()), float(f.max())))
    lo = max(a for a, _ in spans) if overlap else min(a for a, _ in spans)
    hi = min(b for _, b in spans) if overlap else max(b for _, b in spans)
    if t_from is not None:
        lo = max(lo, t_from) if overlap else t_from
    if t_to is not None:
        hi = min(hi, t_to) if overlap else t_to
    if overlap and lo > hi:
        raise MergeError("这几份数据的时间没有重叠的部分：请检查各份的时区和钟差，或把时间范围改成“全部时间”", field="range")
    if lo > hi:
        raise MergeError("时间范围的起点晚于终点", field="from")
    rep["range"] = [lo, hi]

    inside: List[np.ndarray] = []
    for s in sources:
        ok = np.isfinite(s.t)
        ins = ok & (s.t >= lo) & (s.t <= hi)
        inside.append(ins)
        rep["inputs"].append({"label": s.label, "rows_outside": int((ok & ~ins).sum()), "rows_used": int(ins.sum())})

    value_cols: List[str] = []
    cols: "OrderedDict[str, np.ndarray]" = OrderedDict()
    if mode == "bin":
        b = float(bin_seconds)
        if not (math.isfinite(b) and b > 0):
            raise MergeError("区间长度须为正数", field="bin")
        if agg not in AGGS:
            raise MergeError(f"不认识的汇总方式「{agg}」：可选平均值、中位数、最后一个、第一个、最小值、最大值", field="agg")
        origin = 0.0 if bin_origin is None else float(bin_origin)
        i0 = int(_floor_div(np.array([lo - origin]), b)[0])
        i1 = int(_floor_div(np.array([hi - origin]), b)[0])
        nb = i1 - i0 + 1
        if nb > MAX_OUT_ROWS:
            raise MergeError(f"按这个区间长度会分成 {nb} 个区间，超过 {MAX_OUT_ROWS} 个的上限：请把区间放大", field="bin")
        times = origin + (i0 + np.arange(nb)) * b
        for s, ins, info in zip(sources, inside, rep["inputs"]):
            order = np.flatnonzero(ins)
            order = order[np.argsort(s.t[order], kind="stable")]
            idx = _floor_div(s.t[order] - origin, b) - i0
            idx = np.clip(idx, 0, nb - 1)
            if s.columns:
                valid_row = np.zeros(order.size, dtype=bool)
                for v in s.columns.values():
                    valid_row |= np.isfinite(v[order])
            else:
                valid_row = np.ones(order.size, dtype=bool)
            cnt = np.bincount(idx[valid_row], minlength=nb).astype(float)
            few = cnt < max(1, int(min_count))
            for name, v in s.columns.items():
                a = _agg_bins(idx, v[order], nb, agg)
                a[few] = np.nan
                nm = _free(cols, name)
                cols[nm] = a
                value_cols.append(nm)
            cols[_free(cols, f"{s.label}{count_suffix}")] = cnt
            info["bins_with_data"] = int((cnt > 0).sum())
            info["bins_below_min"] = int(((cnt > 0) & few).sum())
        rep.update(bin_seconds=b, agg=agg, min_count=int(min_count), bins=nb, bin_origin=origin)
    elif mode == "asof":
        if direction not in ("nearest", "backward", "forward"):
            raise MergeError("对齐方向只能是 nearest（最近）、backward（不晚于）或 forward（不早于）", field="direction")
        tol = float(tolerance)
        if not (math.isfinite(tol) and tol >= 0):
            raise MergeError("容许的时间差须为不小于 0 的数字", field="tolerance")
        base, bins0 = sources[0], inside[0]
        border = np.flatnonzero(bins0)
        border = border[np.argsort(base.t[border], kind="stable")]
        times = base.t[border]
        for name, v in base.columns.items():
            nm = _free(cols, name)
            cols[nm] = v[border].astype(float)
            value_cols.append(nm)
        for s, ins, info in zip(sources[1:], inside[1:], rep["inputs"][1:]):
            o = np.flatnonzero(np.isfinite(s.t))          # 对齐用这份的全部读数（不只范围内的）
            o = o[np.argsort(s.t[o], kind="stable")]
            ts = s.t[o]
            pick = np.full(times.size, -1, dtype=np.int64)
            lag = np.full(times.size, np.nan)
            if ts.size:
                bi = np.searchsorted(ts, times, side="right") - 1      # 不晚于的最后一个
                fi = np.searchsorted(ts, times, side="left")           # 不早于的第一个
                db = np.where(bi >= 0, times - ts[np.clip(bi, 0, None)], np.inf)
                df = np.where(fi < ts.size, ts[np.clip(fi, None, ts.size - 1)] - times, np.inf)
                if direction == "backward":
                    use_b = np.ones(times.size, dtype=bool)
                elif direction == "forward":
                    use_b = np.zeros(times.size, dtype=bool)
                else:
                    use_b = db <= df
                cand = np.where(use_b, bi, fi)
                dist = np.where(use_b, db, df)
                good = np.isfinite(dist) & (dist <= tol + 1e-9)
                pick[good] = cand[good]
                lag[good] = np.where(use_b, -db, df)[good]      # 取到的读数比这一行晚多少秒（早为负）
            for name, v in s.columns.items():
                vs = v[o]
                a = np.full(times.size, np.nan)
                a[pick >= 0] = vs[pick[pick >= 0]]
                nm = _free(cols, name)
                cols[nm] = a
                value_cols.append(nm)
            cols[_free(cols, f"{s.label}{lag_suffix}")] = lag
            info["matched"] = int((pick >= 0).sum())
            info["unmatched"] = int((pick < 0).sum())
        rep.update(tolerance=tol, direction=direction)
    else:
        allt = np.concatenate([np.round(s.t[ins], 3) for s, ins in zip(sources, inside)])
        times = np.unique(allt)
        if times.size > MAX_OUT_ROWS:
            raise MergeError(f"合并后有 {times.size} 个不同时刻，超过 {MAX_OUT_ROWS} 行的上限", field="mode")
        for s, ins, info in zip(sources, inside, rep["inputs"]):
            o = np.flatnonzero(ins)
            o = o[np.argsort(s.t[o], kind="stable")]
            ts = np.round(s.t[o], 3)
            # 同一时刻有几行时取最后一行（排序是稳定的，同一时刻内仍按文件里的顺序）
            u, last = np.unique(ts[::-1], return_index=True)
            rows = o[::-1][last]
            pos = np.searchsorted(times, u)
            info["same_time_rows"] = int(ts.size - u.size)
            for name, v in s.columns.items():
                a = np.full(times.size, np.nan)
                a[pos] = v[rows]
                nm = _free(cols, name)
                cols[nm] = a
                value_cols.append(nm)
            info["matched"] = int(u.size)

    # 缺失值处理
    filled_total = 0
    if missing == "ffill":
        lim = int(ffill_limit)
        if lim < 1:
            raise MergeError("向前填补的行数须为不小于 1 的整数", field="ffill_limit")
        for name in value_cols:
            cols[name], k = _ffill(cols[name], lim)
            filled_total += k
        rep["filled"] = filled_total
    if missing == "drop" and value_cols:
        keep = np.ones(times.size, dtype=bool)
        for name in value_cols:
            keep &= np.isfinite(cols[name])
        rep["dropped_rows"] = int((~keep).sum())
        if not keep.any():
            raise MergeError("删去有缺失的行以后一行也不剩：请换成“保留缺失”或“向前填补”，或把区间放大、容许的时间差放大",
                             field="missing")
        times = times[keep]
        for k in list(cols):
            cols[k] = cols[k][keep]
    if times.size == 0:
        raise MergeError("合并结果是空的：所选时间范围里没有读数")
    rep["rows_out"] = int(times.size)
    rep["missing_rate"] = OrderedDict((k, float(np.mean(~np.isfinite(cols[k]))) if cols[k].size else 0.0)
                                      for k in value_cols)
    rep["value_columns"] = value_cols
    return times, cols, rep


# ====================================================================== 输出时间
def format_times(t: np.ndarray, tz: tzinfo, relative: bool = False, unit_seconds: float = 3600.0) -> List[str]:
    """秒 → ISO 8601 文字（输出时区）；UTC 写 Z。有不是整秒的时间时带小数秒。相对时间写成数字（unit_seconds 为单位）。"""
    if relative:
        return [f"{x / unit_seconds:.10g}" for x in t]
    frac = bool(np.any(np.abs(t - np.round(t)) > 5e-7))
    out: List[str] = []
    for x in t:
        d = _EPOCH0 + timedelta(seconds=float(np.round(x, 6)))
        d = d.astimezone(tz)
        s = d.isoformat(timespec="milliseconds" if frac else "seconds")
        if s.endswith("+00:00") and tz is timezone.utc:
            s = s[:-6] + "Z"
        out.append(s)
    return out


def local_origin(tz: tzinfo, at: float) -> float:
    """区间按输出时区的整点对齐：取 at 这一刻输出时区的时差，返回对齐用的原点（秒）。"""
    off = (_EPOCH0 + timedelta(seconds=float(at))).astimezone(tz).utcoffset() or timedelta(0)
    return -off.total_seconds()
