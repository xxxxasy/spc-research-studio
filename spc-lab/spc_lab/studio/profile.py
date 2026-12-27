"""“我的偏好”页的数据：保存在你电脑上的一份可查看、可修改、可删除的 JSON 文件。

控制台不重新训练任何模型，而是把你常用的做法记下来，用来预填默认值和给出“推荐下一步”：

- 常用参数（目标 ARL₀ 单变量 / 多元、容差、偏移网格、重复次数、随机种子习惯）；
- 常用故障场景和过程设定；
- 自定义统计量（指向“方法论”页保存过的统计量编号；统计量本身仍由 method_api 管理）；
- 写作偏好（自由文字 + 术语替换）；
- 我改过的解读（原文 → 改后，最多保留 MAX_EDITS 条，超出时丢掉最早的）；
- 常用操作顺序（由网页发来的页面访问序列汇总成“从哪页到哪页”的次数，导出每页最常去的 3 个下一页）。

每一条都带来源：“我填写的”或“自动记录的”，都可以单独删除；也可以整体清空、导出、导入。
文件位置：$SPC_LAB_HOME/profile.json（缺省 ~/.spc-lab/profile.json），原子写入、权限 600、总大小有上限。
自动记录页面顺序默认关闭，用户在页面上勾选后才记。选择存在 record_pages 里；旧版本默认写进文件的
"recording": true 不算用户的选择，读的时候不看它（以前记下的次数照样保留）。偏好只在本机，不会自动发给任何服务；
只有你用自己的密钥使用 AI（AI 助手对话、问 AI、AI 解读、AI 润色报告）时，“写作偏好”一节
（最多约 600 字，见 style_prompt）会附在发给你自己配置的 AI 接口的请求里。
"""
from __future__ import annotations

import copy
import json
import math
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import securestore
from .api import InputError, range_text, bad_request

VERSION = 1
SRC_MANUAL = "我填写的"
SRC_AUTO = "自动记录的"
SOURCES = (SRC_MANUAL, SRC_AUTO)

MAX_FILE_BYTES = 256 * 1024          # 整个偏好文件的上限
MAX_IMPORT_BYTES = 512 * 1024        # 导入时接受的原始 JSON 上限（清理后仍要小于 MAX_FILE_BYTES）
MAX_TEXT = 2000                      # 一般文字字段
MAX_SHORT = 120                      # 标题、术语等短字段
MAX_SETTINGS_CHARS = 6000            # 一个场景里附带的设置（JSON）上限
MAX_EDITS = 50
MAX_TRANSITIONS = 400
MAX_VISITS_PER_CALL = 200
TOP_NEXT = 3
SECTION_CAPS = {"params": 20, "scenarios": 30, "custom_stats": 60, "style": 60, "edits": MAX_EDITS,
                "sequences": MAX_TRANSITIONS}
SECTION_TITLES = {"params": "常用参数", "scenarios": "场景", "custom_stats": "自定义统计量",
                  "style": "写作偏好", "edits": "改过的解读", "sequences": "页面顺序记录"}
SECTIONS = tuple(SECTION_TITLES)

# 常用参数：键 → (说明, 类型, 下限, 上限)
PARAM_KEYS: Dict[str, tuple] = {
    "target_arl0_uni": ("目标 ARL₀（单变量）", float, 10, 100000),
    "target_arl0_multi": ("目标 ARL₀（多元）", float, 10, 100000),
    "tolerance": ("ARL₀ 相对容差（%，偏移扫描的通过判据 max(容差 × 目标, 3·SE)）", float, 0.1, 50),
    "shift_grid": ("偏移网格 δ（起点、终点、步长）", "grid", None, None),
    "replications": ("重复次数", int, 50, 1000000),
    "seed_habit": ("随机种子习惯", "seed", None, None),
}
_PAGE_RE = re.compile(r"^[a-z][a-z0-9_]{0,23}$")
_ID_RE = re.compile(r"^i[0-9a-f]{10}$")
_METHOD_ID_RE = re.compile(r"^custom_[0-9a-f]{10}$")
_LOCK = threading.RLock()


# ====================================================================== 文件
def _home() -> Path:
    from .resources import user_home   # 当前账号的数据目录（单用户时就是 SPC_LAB_HOME，默认 ~/.spc-lab）
    return user_home()


def profile_file() -> Path:
    return _home() / "profile.json"


def _empty() -> Dict[str, Any]:
    return {"version": VERSION, "recording": False, "updated": "", **{s: [] for s in SECTIONS}}


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _new_id() -> str:
    return "i" + secrets.token_hex(5)


def _dump(obj: Dict[str, Any]) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1)


def _load() -> Dict[str, Any]:
    f = profile_file()
    try:
        raw = securestore.read_text(f)
    except (OSError, ValueError):
        return _empty()
    if len(raw.encode("utf-8")) > MAX_IMPORT_BYTES:
        return _empty()
    try:
        data = json.loads(raw)
    except ValueError:
        return _empty()
    try:
        return _sanitize(data)
    except InputError:
        return _empty()


def _write(p: Dict[str, Any]) -> None:
    p["updated"] = _now()
    text = _dump(p)
    if len(text.encode("utf-8")) > MAX_FILE_BYTES:
        raise InputError(f"“我的偏好”超过 {MAX_FILE_BYTES // 1024} KB 的上限，请先删掉一些条目（例如很长的解读或场景）")
    f = profile_file()
    f.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    securestore.write_text(f, text)   # 先写临时文件再替换（权限 600）；登录并加密时写成密文


# ====================================================================== 清理与检查
def _text(v: Any, n: int = MAX_TEXT, keep_newlines: bool = True) -> str:
    s = "" if v is None else str(v)
    s = "".join(ch for ch in s if ch in "\n\t" or ord(ch) >= 32)
    if not keep_newlines:
        s = " ".join(s.split())
    return s.strip()[:n]


def _num(v: Any, kind, lo: float, hi: float, label: str):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise InputError(f"“{label}”须为数字") from None
    if not math.isfinite(x) or not lo <= x <= hi:
        raise InputError(f"“{label}”{range_text(lo, hi)}")
    if kind is int and not x.is_integer():
        raise InputError(f"“{label}”须为整数") from None
    return int(x) if kind is int else round(x, 6)


def _param_value(key: str, v: Any) -> Any:
    if key not in PARAM_KEYS:
        raise InputError("不认识的常用参数")
    label, kind, lo, hi = PARAM_KEYS[key]
    if kind == "grid":
        if not isinstance(v, dict):
            raise InputError("偏移网格须包含起点、终点和步长")
        start = _num(v.get("start"), float, 0, 20, "δ 起点")
        stop = _num(v.get("stop"), float, 0, 20, "δ 终点")
        step = _num(v.get("step"), float, 0.01, 20, "δ 步长")
        if stop < start:
            raise InputError("δ 终点不能小于起点")
        if (stop - start) / step > 200:
            raise InputError("偏移网格最多 200 个点，请加大步长")
        return {"start": start, "stop": stop, "step": step}
    if kind == "seed":
        if not isinstance(v, dict):
            v = {"mode": "fixed", "seed": v}
        mode = v.get("mode")
        if mode not in ("fixed", "random"):
            raise InputError("随机种子习惯须为“固定”或“每次随机”")
        out: Dict[str, Any] = {"mode": mode}
        if mode == "fixed":
            out["seed"] = _num(v.get("seed"), int, 0, 2 ** 32 - 1, "随机种子")
        return out
    return _num(v, kind, lo, hi, label)


def _settings_dict(v: Any) -> Optional[Dict[str, Any]]:
    """场景附带的设置（例如“单条路径与 ARL”页的过程和故障），只保留可 JSON 化的内容并限制大小。"""
    if v in (None, "", {}):
        return None
    if not isinstance(v, dict):
        raise InputError("场景设置须为对象")
    try:
        text = json.dumps(v, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        raise InputError("场景设置里有无法保存的内容") from None
    if len(text) > MAX_SETTINGS_CHARS:
        raise InputError(f"场景设置太长（上限 {MAX_SETTINGS_CHARS} 字）")
    return json.loads(text)


def _clean_item(section: str, item: Any, source: str) -> Dict[str, Any]:
    if not isinstance(item, dict):
        raise InputError("条目须为对象")
    if source not in SOURCES:
        source = SRC_MANUAL
    out: Dict[str, Any] = {"id": item["id"] if _ID_RE.match(str(item.get("id", ""))) else _new_id(),
                           "source": source, "updated": _text(item.get("updated"), 30, False) or _now()}
    if section == "params":
        key = str(item.get("key", ""))
        out.update(key=key, value=_param_value(key, item.get("value")))
    elif section == "scenarios":
        title = _text(item.get("title"), MAX_SHORT, False)
        if not title:
            raise InputError("请给场景起个名字")
        out.update(title=title, note=_text(item.get("note")), settings=_settings_dict(item.get("settings")))
    elif section == "custom_stats":
        mid = str(item.get("method_id", "")).strip()
        if not _METHOD_ID_RE.match(mid):
            raise InputError("自定义统计量编号不对（应形如 custom_0123456789）")
        out.update(method_id=mid, name=_text(item.get("name"), MAX_SHORT, False), note=_text(item.get("note")))
    elif section == "style":
        kind = item.get("kind", "note")
        if kind == "term":
            frm, to = _text(item.get("from"), MAX_SHORT, False), _text(item.get("to"), MAX_SHORT, False)
            if not frm or not to:
                raise InputError("术语替换要同时填“原来的说法”和“我想用的说法”")
            out.update(kind="term", **{"from": frm, "to": to})
        elif kind == "note":
            text = _text(item.get("text"))
            if not text:
                raise InputError("写作风格说明不能为空")
            out.update(kind="note", text=text)
        else:
            raise InputError("写作风格条目的类型不对")
    elif section == "edits":
        orig, edited = _text(item.get("original")), _text(item.get("edited"))
        if not orig or not edited:
            raise InputError("“原解读”和“改后的解读”都要填")
        out.update(original=orig, edited=edited, context=_text(item.get("context"), MAX_SHORT, False))
    elif section == "sequences":
        frm, to = str(item.get("from", "")), str(item.get("to", ""))
        if not _PAGE_RE.match(frm) or not _PAGE_RE.match(to) or frm == to:
            raise InputError("操作顺序里的页面名不对")
        out.update(**{"from": frm, "to": to}, count=_num(item.get("count", 1), int, 1, 10 ** 9, "次数"))
    else:
        raise InputError("不认识的偏好分类")
    return out


def _sanitize(data: Any) -> Dict[str, Any]:
    """把读到或导入的偏好清理成合法格式：丢掉不认识的字段和坏条目，按上限截断。"""
    if not isinstance(data, dict):
        raise InputError("“我的偏好”须为 JSON 对象")
    p = _empty()
    # 只认用户自己勾选过的 record_pages；旧文件里的 "recording": true 是以前的默认值，不当作用户的选择
    if isinstance(data.get("record_pages"), bool):
        p["record_pages"] = data["record_pages"]
    p["recording"] = p.get("record_pages") is True
    p["updated"] = _text(data.get("updated"), 30, False)
    for s in SECTIONS:
        items = data.get(s)
        if not isinstance(items, list):
            continue
        seen = set()
        for it in items:
            try:
                c = _clean_item(s, it, it.get("source") if isinstance(it, dict) else SRC_MANUAL)
            except InputError:
                continue
            if c["id"] in seen:
                c["id"] = _new_id()
            seen.add(c["id"])
            p[s].append(c)
        _dedupe(p, s)
        p[s] = p[s][-SECTION_CAPS[s]:]
    return p


def _dedupe(p: Dict[str, Any], s: str) -> None:
    """常用参数每个键只留一条（后来的为准）；操作顺序每对页面只留一条（次数相加）。"""
    if s == "params":
        last: Dict[str, Dict[str, Any]] = {}
        for it in p[s]:
            last[it["key"]] = it
        p[s] = [it for it in p[s] if last[it["key"]] is it]
    elif s == "sequences":
        acc: Dict[tuple, Dict[str, Any]] = {}
        for it in p[s]:
            k = (it["from"], it["to"])
            if k in acc:
                acc[k]["count"] += it["count"]
            else:
                acc[k] = it
        p[s] = list(acc.values())


# ====================================================================== 写作偏好（给 AI 用）
MAX_STYLE_PROMPT = 600


def style_prompt(max_chars: int = MAX_STYLE_PROMPT, p: Optional[Dict[str, Any]] = None) -> str:
    """把“写作偏好”整理成一段短文字（写作说明 + “原来的说法 → 我想用的说法”），最多 max_chars 字。

    偏好为空、没有写作偏好或读不到文件时返回空字符串。只读，不改偏好。
    """
    if p is None:
        try:
            with _LOCK:
                p = _load()
        except Exception:   # 读偏好出任何问题都不影响 AI 功能
            return ""
    items = p.get("style") or []
    notes = [" ".join(str(it.get("text") or "").split()) for it in items if it.get("kind") == "note"]
    terms = [(str(it.get("from") or "").strip(), str(it.get("to") or "").strip())
             for it in items if it.get("kind") == "term"]
    lines: List[str] = []
    for n in notes:
        if n:
            lines.append("- " + n)
    t = "；".join(f"“{a}” → “{b}”" for a, b in terms if a and b)
    if t:
        lines.append("- 术语替换（原来的说法 → 我想用的说法）：" + t)
    text = "\n".join(lines).strip()
    if len(text) > max_chars:
        text = text[:max(0, max_chars - 1)].rstrip() + "…"
    return text


# ====================================================================== 汇总
def next_pages(p: Dict[str, Any], top: int = TOP_NEXT) -> Dict[str, List[Dict[str, Any]]]:
    """每页最常去的下一页（按次数从多到少，次数相同按页面名），最多 top 个。"""
    by: Dict[str, List[Dict[str, Any]]] = {}
    for it in p.get("sequences", []):
        by.setdefault(it["from"], []).append({"page": it["to"], "count": it["count"]})
    return {k: sorted(v, key=lambda x: (-x["count"], x["page"]))[:top] for k, v in sorted(by.items())}


def _params(p: Dict[str, Any]) -> Dict[str, Any]:
    return {it["key"]: it["value"] for it in p.get("params", [])}


def _grid_list(g: Dict[str, Any], max_points: int = 40) -> List[float]:
    out, x, i = [], g["start"], 0
    while x <= g["stop"] + 1e-9 and len(out) < max_points:
        out.append(round(x, 6))
        i += 1
        x = g["start"] + i * g["step"]
    return out


def _fmt(x: float) -> str:
    return f"{x:g}"


def _precision(reps: int) -> str:
    return "fast" if reps <= 500 else ("std" if reps <= 2000 else "fine")


def defaults_for(page: str, p: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """某一页可以用偏好预填的字段：{page, fields: {元素 id: 值}, target: {uni, multi, ids}}。

    目标 ARL₀ 要看变量个数（单变量 / 多元），所以单独放在 target 里，由网页按当前维数挑一个；
    其他字段直接按元素 id 给值。偏好里没有相应参数时对应字段不出现。
    """
    page = str(page or "")
    if p is None:
        with _LOCK:
            p = _load()
    v = _params(p)
    fields: Dict[str, Any] = {}
    target_ids: List[str] = []
    grid = v.get("shift_grid")
    seed = v.get("seed_habit") or {}
    fixed_seed = seed.get("seed") if seed.get("mode") == "fixed" else None
    reps = v.get("replications")
    if page == "sweep":
        target_ids = ["swTarget"]
        if "tolerance" in v:
            fields["swTol"] = v["tolerance"]
        if grid:
            fields.update(swStart=grid["start"], swStop=grid["stop"], swStep=grid["step"])
        if reps:
            fields["swPrecision"] = _precision(reps)
    elif page == "sim":
        target_ids = ["target"]
        if grid:
            pts = [x for x in _grid_list(grid) if x > 0]
            if pts:
                fields["deltas"] = ", ".join(_fmt(x) for x in pts)
        if fixed_seed is not None:
            fields["seed"] = fixed_seed
    elif page == "cmp":
        target_ids = ["cmpTarget"]
        if grid:
            pts = [x for x in _grid_list(grid) if x > 0]
            if pts:
                fields["cmpDeltas"] = ", ".join(_fmt(x) for x in pts)
        if reps:
            fields["cmpPrec"] = _precision(reps)
    elif page == "opt":
        if "target_arl0_uni" in v:
            fields["optArl0"] = v["target_arl0_uni"]
        if fixed_seed is not None:
            fields["optSeed"] = fixed_seed
    target = None
    if target_ids and ("target_arl0_uni" in v or "target_arl0_multi" in v):
        target = {"uni": v.get("target_arl0_uni"), "multi": v.get("target_arl0_multi"), "ids": target_ids}
    return {"page": page, "fields": fields, "target": target, "has_defaults": bool(fields or target)}


def _available_methods() -> List[Dict[str, Any]]:
    """“方法论”页保存过的自定义统计量（只读列表；读不到时为空）。"""
    try:
        from . import method_api
        return [{"id": m.get("id"), "name": m.get("name"), "kind": m.get("kind"), "dim": m.get("dim")}
                for m in method_api.list_api({}).get("methods", [])]
    except Exception:   # 方法论模块不可用时不影响偏好
        return []


def _view(p: Dict[str, Any]) -> Dict[str, Any]:
    f = profile_file()
    return {"profile": p, "next_pages": next_pages(p), "custom_stats_available": _available_methods(),
            "file": str(f), "exists": f.exists(), "titles": SECTION_TITLES,
            "param_keys": {k: v[0] for k, v in PARAM_KEYS.items()}, "sources": list(SOURCES),
            "limits": {"file_kb": MAX_FILE_BYTES // 1024, **{f"max_{k}": v for k, v in SECTION_CAPS.items()}}}


# ====================================================================== 接口
def get_api(req: Dict[str, Any] = None) -> Dict[str, Any]:
    """POST /api/profile/get → 偏好全文、每页常去的下一页、可链接的自定义统计量。"""
    with _LOCK:
        return _view(_load())


def save_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """POST /api/profile/save

    - {"recording": true/false}：用户打开或关闭自动记录（存成 record_pages，下次打开仍然有效）；
    - {"section": 分区, "item": {...}, "id": 可选}：新增一条，给 id 则改写那一条；
      常用参数可以一次给多个：{"section": "params", "values": {键: 值, ...}}；
    - "auto": true 表示这条是自动记录的（默认算“我填写的”）。
    """
    with _LOCK:
        p = _load()
        if "recording" in req and "section" not in req:
            p["recording"] = p["record_pages"] = bool(req["recording"])
            _write(p)
            return _view(p)
        section = req.get("section")
        if section not in SECTIONS:
            raise InputError("不认识的偏好分类")
        source = SRC_AUTO if req.get("auto") else SRC_MANUAL
        if section == "params" and isinstance(req.get("values"), dict):
            vals = req["values"]
            if not vals:
                raise InputError("没有要保存的参数")
            new = [_clean_item("params", {"key": k, "value": v}, source) for k, v in vals.items()]
            keys = {it["key"] for it in new}
            p["params"] = [it for it in p["params"] if it["key"] not in keys] + new
        else:
            item = req.get("item") or {}
            if not isinstance(item, dict):
                raise InputError("要保存的条目格式不对（应为一组设置），请刷新页面后再试", field="item")
            item = dict(item)
            iid = req.get("id") or item.get("id")
            if iid:
                idx = next((i for i, it in enumerate(p[section]) if it["id"] == iid), None)
                if idx is None:
                    raise InputError("找不到要修改的条目（可能已删除）")
                item["id"] = iid
                item.pop("updated", None)
                p[section][idx] = _clean_item(section, item, source)
            else:
                item.pop("id", None)
                item.pop("updated", None)
                c = _clean_item(section, item, source)
                if section == "params":
                    p[section] = [it for it in p[section] if it["key"] != c["key"]]
                if section == "custom_stats" and any(it["method_id"] == c["method_id"] for it in p[section]):
                    raise InputError("这个统计量已经在偏好里了")
                p[section].append(c)
        _dedupe(p, section)
        p[section] = p[section][-SECTION_CAPS[section]:]
        _write(p)
        return _view(p)


def delete_item_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """POST /api/profile/delete_item {section, id}"""
    section = req.get("section")
    if section not in SECTIONS:
        raise InputError("不认识的偏好分类")
    with _LOCK:
        p = _load()
        before = len(p[section])
        p[section] = [it for it in p[section] if it["id"] != req.get("id")]
        if len(p[section]) == before:
            raise InputError("找不到这一条（可能已删除）")
        _write(p)
        return _view(p)


def clear_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """POST /api/profile/clear {confirm: true, section: 可选}：清空全部偏好或某一类。全部清空时文件也删掉，自动记录回到默认（关闭）。"""
    if req.get("confirm") is not True:
        raise InputError("清空偏好需要确认")
    section = req.get("section")
    with _LOCK:
        p = _load()
        if section:
            if section not in SECTIONS:
                raise InputError("不认识的偏好分类")
            p[section] = []
            _write(p)
        else:
            p = _empty()
            try:
                profile_file().unlink()
            except FileNotFoundError:
                pass
        return _view(p)


def record_visit_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """POST /api/profile/record_visit {visits: ["sim", "sweep", ...]}

    visits 是按时间顺序的页面名（也可以是 {page: ...} 对象）；相邻两页不同就记一次“从前一页到后一页”。
    自动记录关掉时什么都不记。返回本次记了几次和更新后的“常去的下一页”。
    """
    visits = req.get("visits")
    if not isinstance(visits, list):
        raise bad_request("访问过的页面列表")
    pages: List[str] = []
    for v in visits[:MAX_VISITS_PER_CALL]:
        name = v.get("page") if isinstance(v, dict) else v
        name = str(name or "")
        if _PAGE_RE.match(name):
            pages.append(name)
    with _LOCK:
        p = _load()
        if not p["recording"]:
            return {"recorded": 0, "recording": False, "next_pages": next_pages(p)}
        n = 0
        idx = {(it["from"], it["to"]): it for it in p["sequences"]}
        for a, b in zip(pages, pages[1:]):
            if a == b:
                continue
            it = idx.get((a, b))
            if it is None:
                it = {"id": _new_id(), "source": SRC_AUTO, "from": a, "to": b, "count": 0}
                p["sequences"].append(it)
                idx[(a, b)] = it
            it["count"] += 1
            it["updated"] = _now()
            n += 1
        if n:
            if len(p["sequences"]) > MAX_TRANSITIONS:   # 只保留次数最多的
                p["sequences"].sort(key=lambda x: -x["count"])
                p["sequences"] = p["sequences"][:MAX_TRANSITIONS]
            _write(p)
        return {"recorded": n, "recording": True, "next_pages": next_pages(p)}


def export_api(req: Dict[str, Any] = None) -> Dict[str, Any]:
    """POST /api/profile/export → {profile, filename, text}"""
    with _LOCK:
        p = _load()
    out = copy.deepcopy(p)
    out.pop("record_pages", None)   # 开关是这台电脑上的选择，不随文件带走
    out["exported"] = _now()
    out["kind"] = "spc-lab-research-profile"
    return {"profile": out, "filename": "spc-research-profile.json", "text": _dump(out)}


def import_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """POST /api/profile/import {profile: {...} 或 text: "...", mode: "replace" | "merge"}

    旧版本导出的文件也能导入。自动记录的开关不跟着文件变，保持这台电脑上现在的选择。
    """
    data = req.get("profile")
    if data is None and isinstance(req.get("text"), str):
        if len(req["text"].encode("utf-8")) > MAX_IMPORT_BYTES:
            raise InputError("文件太大，不像是偏好文件")
        try:
            data = json.loads(req["text"])
        except ValueError:
            raise InputError("文件不是有效的 JSON") from None
    if not isinstance(data, dict):
        raise InputError("请选择导出的偏好文件（JSON）")
    if len(json.dumps(data, ensure_ascii=False)) > MAX_IMPORT_BYTES:
        raise InputError("文件太大，不像是偏好文件")
    if not any(isinstance(data.get(s), list) for s in SECTIONS) and "recording" not in data:
        raise InputError("这个文件里没有“我的偏好”的内容")
    new = _sanitize(data)
    mode = req.get("mode", "replace")
    if mode not in ("replace", "merge"):
        raise InputError("导入方式须为替换或合并")
    with _LOCK:
        if mode == "merge":
            p = _load()
            for s in SECTIONS:
                ids = {it["id"] for it in p[s]}
                for it in new[s]:
                    if it["id"] in ids:
                        it = {**it, "id": _new_id()}
                    p[s].append(it)
                _dedupe(p, s)
                if s == "custom_stats":
                    seen, keep = set(), []
                    for it in p[s]:
                        if it["method_id"] not in seen:
                            seen.add(it["method_id"])
                            keep.append(it)
                    p[s] = keep
                p[s] = p[s][-SECTION_CAPS[s]:]
        else:
            p = new
            p.pop("record_pages", None)
            cur = _load()
            if "record_pages" in cur:
                p["record_pages"] = cur["record_pages"]
            p["recording"] = cur["recording"]
        _write(p)
        return {**_view(p), "imported": {s: len(new[s]) for s in SECTIONS}}


def defaults_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """POST /api/profile/defaults {page} → defaults_for(page)"""
    page = str(req.get("page", ""))
    if page and not _PAGE_RE.match(page):
        raise InputError("页面名不对")
    with _LOCK:
        p = _load()
    out = defaults_for(page, p)
    out["recording"] = p["recording"]
    return out


ROUTES = {
    "/api/profile/get": get_api,
    "/api/profile/save": save_api,
    "/api/profile/delete_item": delete_item_api,
    "/api/profile/clear": clear_api,
    "/api/profile/record_visit": record_visit_api,
    "/api/profile/export": export_api,
    "/api/profile/import": import_api,
    "/api/profile/defaults": defaults_api,
}
# 导入的偏好可能超过默认 64 KB 请求上限：server.py 可把这些并入 BIG_BODY
BIG_BODY = {"/api/profile/import": MAX_IMPORT_BYTES + 64 * 1024, "/api/profile/save": 128 * 1024}
