"""“我的数据集”库：把控制台里的数据集保存到这台电脑上，下次打开控制台自动放回。

- 存放位置：~/.spc-lab/datasets/（可用环境变量 SPC_LAB_HOME 改目录，测试时用临时目录），和研究笔记本同一个文件夹。
- 每份数据集两个文件：<编号>.csv（数据）和 <编号>.json（名称、来源、各列类型、行列数、生成参数、标签、备注、保存时间）。
  文件名只用程序生成的编号（lib_ 加 12 位十六进制），不用数据集名称，所以名称里写什么都不会写到别的文件夹。
- 写入时先写临时文件再替换，避免写一半损坏；先写 CSV、后写 JSON（JSON 在才算保存成功）。
- 上限：单份数据集 CSV 不超过 50 MB；整个库合计 2 GB（超过时拒绝再保存，请先删掉一些）。
- 数值列按最短可精确还原的写法存（缺失写成空白），文字列原样存；各列是数值还是文字记在 JSON 里，读回时类型不变。
- 模拟数据的生成参数（因果模拟的方程、故障、种子等）随数据集保存，可以“按原参数重新生成”。
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
import secrets
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from . import securestore
from .api import InputError, bad_request
from .store import MAX_CELLS, MAX_DATASETS, STORE, Dataset, DataError, reloadable

FORMAT = "spc-dataset"
VERSION = 1
MAX_DATASET_BYTES = 50 * 1024 * 1024          # 单份数据集（CSV）上限
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024      # 整个库合计（软上限：超过后不再接受新的保存）
MAX_ITEMS = 1000
MAX_TAGS = 10
MAX_TAG_LEN = 30
MAX_NOTE_LEN = 2000
MAX_NAME_LEN = 80
# 启动时自动放回内存仓库的数量：给用户之后载入的示例留出位置（仓库最多 30 份，示例约 10 份）
AUTOLOAD_MAX = MAX_DATASETS - 12
AUTOLOAD_CELLS = MAX_CELLS - 500_000

_ID_RE = re.compile(r"^lib_[0-9a-f]{12}$")
_LOCK = threading.RLock()
_AUTOLOADED = False


# ====================================================================== 路径与名称
def _home() -> Path:
    from .resources import user_home   # 当前账号的数据目录（单用户时就是 SPC_LAB_HOME，默认 ~/.spc-lab）
    return user_home()


def library_dir() -> Path:
    return _home() / "datasets"


def _check_id(v: Any) -> str:
    s = str(v or "").strip()
    if not _ID_RE.match(s):
        raise InputError("数据集库编号不对")
    return s


def _paths(lid: str):
    d = library_dir()
    return d / f"{lid}.csv", d / f"{lid}.json"


def clean_name(s: Any) -> str:
    """显示用名称：去掉控制字符和路径分隔符，压缩空白，最多 80 字。"""
    s = re.sub(r"[\x00-\x1f\x7f/\\]+", " ", str(s or ""))
    s = re.sub(r"\s+", " ", s).strip(" .")
    return s[:MAX_NAME_LEN] or "未命名数据"


def _clean_tags(v: Any) -> List[str]:
    if v is None or v == "":
        return []
    if isinstance(v, str):
        v = re.split(r"[,，;；]", v)
    if not isinstance(v, list):
        raise InputError("标签须为文字列表或用逗号分隔的文字")
    out: List[str] = []
    for t in v:
        t = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]+", " ", str(t))).strip()[:MAX_TAG_LEN]
        if t and t not in out:
            out.append(t)
    if len(out) > MAX_TAGS:
        raise InputError(f"标签最多 {MAX_TAGS} 个")
    return out


def _clean_note(v: Any) -> str:
    if v is None:
        return ""
    if not isinstance(v, str):
        raise InputError("备注须为文字")
    if len(v) > MAX_NOTE_LEN:
        raise InputError(f"备注最多 {MAX_NOTE_LEN} 字")
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", v).strip()


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())


# ====================================================================== 文件读写
def _atomic_write(f: Path, body: bytes) -> None:
    securestore.write_bytes(f, body)   # 先写临时文件再替换（权限 600）；登录并加密时写成密文


def _num_cell(v: float) -> str:
    v = float(v)
    if math.isnan(v):
        return ""
    if math.isinf(v):
        return "inf" if v > 0 else "-inf"
    return str(int(v)) if v.is_integer() and abs(v) < 1e15 else repr(v)


def dataset_csv(ds: Dataset) -> str:
    """数据集 → CSV 文本（第一行为列名；数值缺失为空白）。"""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    names = list(ds.columns)
    w.writerow(names)
    cols = [ds.columns[c] for c in names]
    num = [ds.is_numeric(c) for c in names]
    for i in range(ds.rows):
        w.writerow([_num_cell(col[i]) if n else col[i] for col, n in zip(cols, num)])
    return buf.getvalue()


def _read_columns(csv_text: str, kinds: List[Dict[str, str]]) -> "OrderedDict[str, Any]":
    rd = csv.reader(io.StringIO(csv_text, newline=""))
    try:
        header = next(rd)
    except StopIteration:
        raise InputError("数据文件是空的")
    names = [k["name"] for k in kinds]
    if header != names:
        raise InputError("数据文件的列名和说明文件对不上")
    raw: List[List[str]] = [[] for _ in names]
    for row in rd:
        if len(row) != len(names):
            raise InputError("数据文件里有一行的列数不对")
        for j, v in enumerate(row):
            raw[j].append(v)
    cols: "OrderedDict[str, Any]" = OrderedDict()
    for k, vals in zip(kinds, raw):
        if k.get("kind") == "number":
            try:
                cols[k["name"]] = np.array([float(v) if v != "" else np.nan for v in vals], dtype=float)
            except ValueError:
                raise InputError(f"数值列「{k['name']}」里有不是数字的内容")
        else:
            cols[k["name"]] = list(vals)
    return cols


def _read_meta(f: Path) -> Optional[Dict[str, Any]]:
    try:
        m = json.loads(securestore.read_text(f))
    except (OSError, ValueError):
        return None
    if not isinstance(m, dict) or m.get("format") != FORMAT or not _ID_RE.match(str(m.get("id", ""))):
        return None
    if m["id"] != f.stem or not isinstance(m.get("columns"), list):
        return None
    return m


def _all_meta() -> List[Dict[str, Any]]:
    d = library_dir()
    if not d.is_dir():
        return []
    out = []
    for f in d.glob("lib_*.json"):
        m = _read_meta(f)
        if m is not None and _paths(m["id"])[0].is_file():
            out.append(m)
    out.sort(key=lambda m: str(m.get("saved") or ""), reverse=True)
    return out


def _get_meta(lid: str) -> Dict[str, Any]:
    m = _read_meta(_paths(lid)[1])
    if m is None or not _paths(lid)[0].is_file():
        raise InputError("数据集库里没有这份数据集（可能已被删除）")
    return m


def _write_meta(m: Dict[str, Any]) -> None:
    _atomic_write(_paths(m["id"])[1], json.dumps(m, ensure_ascii=False, indent=1).encode("utf-8"))


def _json_safe(v: Any, depth: int = 0) -> Any:
    """元信息转成可写进 JSON 的内容（numpy 数字转普通数字，NaN/无穷转 None，过深的结构截断）。"""
    if depth > 12:
        return None
    if isinstance(v, dict):
        return {str(k): _json_safe(x, depth + 1) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_json_safe(x, depth + 1) for x in v]
    if isinstance(v, np.ndarray):
        return _json_safe(v.tolist(), depth + 1)
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return float(v) if math.isfinite(float(v)) else None
    if v is None or isinstance(v, str):
        return v
    return str(v)


def _public(m: Dict[str, Any]) -> Dict[str, Any]:
    kinds = m.get("columns") or []
    return {"id": m["id"], "name": m.get("name", ""), "source": m.get("source", "imported"),
            "origin": m.get("origin", ""), "rows": m.get("rows", 0), "cols": len(kinds),
            "columns": kinds, "numeric": sum(1 for k in kinds if k.get("kind") == "number"),
            "text": sum(1 for k in kinds if k.get("kind") != "number"),
            "meta": m.get("meta") or {}, "tags": m.get("tags") or [], "note": m.get("note", ""),
            "created": m.get("created"), "saved": m.get("saved"), "updated": m.get("updated"),
            "bytes": m.get("bytes", 0), "regenerable": _regen_kind(m.get("meta") or {}) is not None}


def _origin(ds: Dataset) -> str:
    """来源说明：模拟 / 导入 / 示例 / 公开数据集 / 项目文件。"""
    meta = ds.meta or {}
    if ds.source == "simulated":
        return "因果模拟" if meta.get("generator") == "causal_sem" else "模拟"
    if meta.get("sample"):
        return "示例数据"
    if meta.get("public") or ds.name.startswith("公开数据集"):
        return "公开数据集"
    if meta.get("from_project"):
        return "项目文件"
    return "导入"


# ====================================================================== 内存仓库 ↔ 数据集库
def _store_index() -> Dict[str, str]:
    """数据集库编号 → 内存仓库里的数据集编号（已放回内存的那些）。"""
    out: Dict[str, str] = {}
    for d in STORE.list():
        lid = (d.get("meta") or {}).get("library_id")
        if lid and lid not in out:
            out[lid] = d["id"]
    return out


def _store_get(ds_id: Any) -> Dataset:
    try:
        return STORE.get(ds_id)
    except DataError as e:
        raise InputError(str(e))


def _total_bytes(metas: List[Dict[str, Any]], skip: str = "") -> int:
    return sum(int(m.get("bytes") or 0) for m in metas if m["id"] != skip)


def linkable(lid: Any) -> bool:
    """项目文件里带来的库编号能否沿用：本机库里确有这份，且内存里还没有别的数据集占用它。"""
    lid = str(lid or "")
    if not _ID_RE.match(lid) or lid in _store_index():
        return False
    return _read_meta(_paths(lid)[1]) is not None and _paths(lid)[0].is_file()


def saved_copy(lid: Any) -> Optional[Dict[str, Any]]:
    """库编号 lid 在“我的数据集”里确有一份时返回它的公开信息（名称、行列数等），否则 None（不论内存里有没有）。"""
    lid = str(lid or "")
    if not _ID_RE.match(lid):
        return None
    with _LOCK:
        m = _read_meta(_paths(lid)[1])
        return _public(m) if m is not None and _paths(lid)[0].is_file() else None


def save_dataset(ds: Dataset, name: Any = None, tags: Any = None, note: Any = None) -> Dict[str, Any]:
    """把内存里的数据集存进库；这份数据集已经存过（meta.library_id 还在库里）时覆盖原来那份。"""
    with _LOCK:
        metas = _all_meta()
        if len(metas) >= MAX_ITEMS:
            raise InputError(f"数据集库最多存 {MAX_ITEMS} 份；请先删掉一些")
        lid = (ds.meta or {}).get("library_id")
        old = next((m for m in metas if m["id"] == lid), None) if lid else None
        if old is None:
            lid = "lib_" + secrets.token_hex(6)
            while _paths(lid)[1].exists() or _paths(lid)[0].exists():
                lid = "lib_" + secrets.token_hex(6)
        body = dataset_csv(ds).encode("utf-8")
        if len(body) > MAX_DATASET_BYTES:
            raise InputError(f"这份数据集有 {len(body) / 1048576:.1f} MB，超过单份 {MAX_DATASET_BYTES // 1048576} MB 的上限")
        if _total_bytes(metas, skip=lid) + len(body) > MAX_TOTAL_BYTES:
            raise InputError(f"数据集库合计会超过 {MAX_TOTAL_BYTES / 1073741824:.0f} GB 的上限；请先删掉一些不用的数据集")
        meta = {k: v for k, v in (ds.meta or {}).items() if k != "library_id"}
        now = _now_iso()
        m = {"format": FORMAT, "version": VERSION, "id": lid,
             "name": clean_name(name if name not in (None, "") else ds.name),
             "source": ds.source if ds.source in ("simulated", "imported") else "imported",
             "origin": _origin(ds), "rows": ds.rows,
             "columns": [{"name": c, "kind": "number" if ds.is_numeric(c) else "text"} for c in ds.columns],
             "meta": _json_safe(meta),
             "tags": _clean_tags(tags) if tags is not None else (old or {}).get("tags", []),
             "note": _clean_note(note) if note is not None else (old or {}).get("note", ""),
             "created": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ds.created)),
             "saved": (old or {}).get("saved") or now, "updated": now, "bytes": len(body)}
        csv_f, _ = _paths(lid)
        try:
            _atomic_write(csv_f, body)
            _write_meta(m)
        except OSError as e:
            raise InputError(f"保存到数据集库失败（{library_dir()}）：{e}")
        ds.meta["library_id"] = lid
        if m["name"] != ds.name:
            ds.name = m["name"]
        return _public(m)


def load_entry(lid: str) -> Dataset:
    """把库里的一份数据集放回内存仓库（已经在内存里就直接返回那份）。"""
    with _LOCK:
        idx = _store_index()
        if lid in idx:
            return _store_get(idx[lid])
        m = _get_meta(lid)
        csv_f, _ = _paths(lid)
        try:
            text = securestore.read_text(csv_f)
        except (OSError, UnicodeDecodeError) as e:
            raise InputError(f"读不了数据文件 {csv_f.name}：{e}")
        kinds = [k for k in m["columns"] if isinstance(k, dict) and isinstance(k.get("name"), str)]
        if len(kinds) != len(m["columns"]) or not kinds:
            raise InputError("数据集说明文件里的列信息不对")
        cols = _read_columns(text, kinds)
        meta = dict(m.get("meta") or {}) if isinstance(m.get("meta"), dict) else {}
        meta["library_id"] = lid
        try:
            return STORE.add(m.get("name") or "未命名数据", cols, m.get("source", "imported"), meta)
        except DataError as e:
            raise InputError(str(e))


def read_entry(lid: Any) -> Dataset:
    """只读出库里的一份数据集（不放进内存仓库，不占“最多 MAX_DATASETS 份”的名额）：多图对比“多个试验一起评价”时，
    试验数可以超过内存里能同时放的份数。已经在内存里的直接返回那份。"""
    lid = _check_id(lid)
    with _LOCK:
        idx = _store_index()
        if lid in idx:
            return _store_get(idx[lid])
        m = _get_meta(lid)
        csv_f, _ = _paths(lid)
        try:
            text = securestore.read_text(csv_f)
        except (OSError, UnicodeDecodeError) as e:
            raise InputError(f"读不了数据文件 {csv_f.name}：{e}")
        kinds = [k for k in m["columns"] if isinstance(k, dict) and isinstance(k.get("name"), str)]
        if len(kinds) != len(m["columns"]) or not kinds:
            raise InputError("数据集说明文件里的列信息不对")
        cols = _read_columns(text, kinds)
        meta = dict(m.get("meta") or {}) if isinstance(m.get("meta"), dict) else {}
        meta["library_id"] = lid
        out: "OrderedDict[str, Any]" = OrderedDict()
        for k, v in cols.items():
            out[k] = np.asarray(v, dtype=float) if isinstance(v, np.ndarray) else [str(x) for x in v]
        return Dataset(lid, m.get("name") or "未命名数据", m.get("source", "imported"), out, meta)


def autoload() -> Dict[str, Any]:
    """启动时把库里最近保存的数据集放回内存（给之后载入的示例留出位置；放不下的仍在库里，可手动“载入”）。"""
    loaded, skipped, errors = [], [], []
    with _LOCK:
        metas = _all_meta()
        idx = _store_index()
        cells = sum(d["rows"] * d["cols"] for d in STORE.list())
        count = len(STORE.list())
        budget = 0
        for m in metas:
            if m["id"] in idx:
                continue
            size = int(m.get("rows") or 0) * len(m.get("columns") or [])
            if budget >= AUTOLOAD_MAX or count >= AUTOLOAD_MAX or cells + size > AUTOLOAD_CELLS:
                skipped.append(m.get("name", m["id"]))
                continue
            try:
                ds = load_entry(m["id"])
            except InputError as e:
                errors.append(f"{m.get('name', m['id'])}：{e}")
                continue
            loaded.append(ds.name)
            budget += 1
            count += 1
            cells += size
    return {"loaded": loaded, "skipped": skipped, "errors": errors}


def autoload_once() -> Dict[str, Any]:
    """每个进程只在第一次调用时放回（控制台启动时由 samples.load_samples 调用）；出错不影响启动。"""
    global _AUTOLOADED
    with _LOCK:
        if _AUTOLOADED:
            return {"loaded": [], "skipped": [], "errors": []}
        _AUTOLOADED = True
    try:
        return autoload()
    except Exception as e:  # 数据集库读不了不影响控制台启动
        return {"loaded": [], "skipped": [], "errors": [str(e)]}


# ====================================================================== 按原参数重新生成
def _regen_kind(meta: Dict[str, Any]) -> Optional[str]:
    if meta.get("generator") == "causal_sem" and isinstance(meta.get("model_text"), str):
        return "causal"
    if isinstance(meta.get("request"), dict) and meta.get("generator") in (None, "simulate"):
        return "simulate"
    if isinstance(meta.get("request"), dict) and meta.get("generator") == "structure":
        return "structure"
    return None


def _regenerate(m: Dict[str, Any]) -> Dict[str, Any]:
    meta = m.get("meta") or {}
    kind = _regen_kind(meta)
    name = clean_name(f"{m.get('name', '数据')}（重新生成）")
    if kind == "causal":
        from . import causal_api
        req = {"text": meta["model_text"], "kind": meta.get("model_kind"), "seed": meta.get("seed", 1),
               "n": meta.get("n", 1000), "burn_in": meta.get("burn_in", 200), "name": name}
        if meta.get("fault"):
            req["fault"] = meta["fault"]
        return causal_api.causal_simulate(req)
    if kind == "simulate":
        from . import api
        return api.data_simulate(dict(meta["request"], name=name))
    if kind == "structure":
        from . import structures
        return structures.simulate_api(dict(meta["request"], name=name))
    raise InputError("这份数据集没有记录完整的生成参数，不能重新生成（只有模拟页和因果模拟生成、且记下了参数的数据才可以）")


# ====================================================================== 网页接口
def _list_payload() -> Dict[str, Any]:
    metas = _all_meta()
    return {"items": [_public(m) for m in metas], "loaded": _store_index(),
            "total_bytes": _total_bytes(metas), "max_bytes": MAX_TOTAL_BYTES,
            "max_dataset_bytes": MAX_DATASET_BYTES, "dir": str(library_dir())}


def list_api(req: Dict[str, Any] = None) -> Dict[str, Any]:
    """{} → {items: [...], loaded: {库编号: 内存编号}, total_bytes, max_bytes, max_dataset_bytes, dir}"""
    with _LOCK:
        return _list_payload()


def save_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """{dataset: 内存数据集编号, name?, tags?, note?} → {item, datasets, ...列表}"""
    ds = _store_get(req.get("dataset"))
    item = save_dataset(ds, req.get("name"), req.get("tags"), req.get("note"))
    return {"item": item, "datasets": STORE.list(), **list_api()}


def delete_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """{id} → 从库里删掉（内存里已放回的那份保留，但不再算“已保存”）。"""
    lid = _check_id(req.get("id"))
    with _LOCK:
        _get_meta(lid)
        csv_f, json_f = _paths(lid)
        try:
            json_f.unlink()
            if csv_f.exists():
                csv_f.unlink()
        except OSError as e:
            raise InputError(f"删除失败：{e}")
        for d in STORE.list():
            if (d.get("meta") or {}).get("library_id") == lid:
                try:
                    STORE.get(d["id"]).meta.pop("library_id", None)
                except DataError:
                    pass
        return {"datasets": STORE.list(), **_list_payload()}


def rename_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """{id, name?, tags?, note?} → 改名、改标签或备注（内存里已放回的那份同步改名）。"""
    lid = _check_id(req.get("id"))
    with _LOCK:
        m = _get_meta(lid)
        if req.get("name") is not None:
            if not str(req["name"]).strip():
                raise InputError("名称不能为空")
            m["name"] = clean_name(req["name"])
        if req.get("tags") is not None:
            m["tags"] = _clean_tags(req["tags"])
        if req.get("note") is not None:
            m["note"] = _clean_note(req["note"])
        m["updated"] = _now_iso()
        try:
            _write_meta(m)
        except OSError as e:
            raise InputError(f"保存失败：{e}")
        idx = _store_index()
        if lid in idx:
            try:
                STORE.get(idx[lid]).name = m["name"]
            except DataError:
                pass
        return {"item": _public(m), "datasets": STORE.list(), **_list_payload()}


def load_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """{id} → 放回内存仓库，{dataset, datasets, already}"""
    lid = _check_id(req.get("id"))
    already = lid in _store_index()
    ds = load_entry(lid)
    return {"dataset": ds.info(), "datasets": STORE.list(), "already": already}


def export_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """{id} → {filename, csv}（不用先载入）"""
    lid = _check_id(req.get("id"))
    with _LOCK:
        m = _get_meta(lid)
        try:
            text = securestore.read_text(_paths(lid)[0])
        except (OSError, UnicodeDecodeError) as e:
            raise InputError(f"读不了数据文件：{e}")
    safe = "".join(ch for ch in m.get("name", "") if ch not in '\\/:*?"<>|')[:80] or "数据集"
    return {"filename": f"{safe}.csv", "csv": text}


def regenerate_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """{id} → 按保存的生成参数重新生成一份新的内存数据集，{dataset, datasets, identical}"""
    lid = _check_id(req.get("id"))
    with _LOCK:
        m = _get_meta(lid)
        try:
            old_text = securestore.read_text(_paths(lid)[0])
        except (OSError, UnicodeDecodeError):
            old_text = None
    r = _regenerate(m)
    new = _store_get(r["dataset"]["id"])
    identical = old_text is not None and dataset_csv(new) == old_text
    return {"dataset": r["dataset"], "datasets": STORE.list(), "identical": identical}


# ====================================================================== 导入后自动保存
# 设置存在 datasets/preferences.json（文件名不以 lib_ 开头，不会被当成一份数据集）。
# 自动保存总是新建一份库条目（刚导入的数据集还没有库编号），所以不会覆盖已经保存过的任何数据。
PREF_DEFAULTS = {"auto_save_imports": True}


def _prefs_file() -> Path:
    return library_dir() / "preferences.json"


def get_prefs() -> Dict[str, Any]:
    """当前设置。第一次读（还没有设置文件）时定下缺省值并写进文件，以后不再变：
    新用户缺省打开“导入后自动保存”；以前用过控制台的老用户（库里已经有自己保存的数据集）缺省不打开，
    并标 choice_needed，网页在开关旁说明这项是新的、要的话自己勾选——不替老用户悄悄改变以前的习惯。"""
    out = dict(PREF_DEFAULTS)
    try:
        f = _prefs_file()
        if f.is_file():
            m = json.loads(securestore.read_text(f))
            if isinstance(m, dict) and isinstance(m.get("auto_save_imports"), bool):
                out["auto_save_imports"] = m["auto_save_imports"]
                if m.get("choice_needed") is True:
                    out["choice_needed"] = True
            return out
        old_user = bool(_all_meta())
        out["auto_save_imports"] = not old_user
        if old_user:
            out["choice_needed"] = True
        try:
            with _LOCK:
                library_dir().mkdir(parents=True, exist_ok=True)
                _atomic_write(f, json.dumps(out, ensure_ascii=False).encode("utf-8"))
        except OSError:
            pass
    except Exception:   # 读不了（损坏、加密且未登录）就按缺省
        pass
    return out


def prefs_api(req: Dict[str, Any] = None) -> Dict[str, Any]:
    """{auto_save_imports?: bool} → 当前设置。不带参数时只读。"""
    req = req or {}
    cur = get_prefs()
    if "auto_save_imports" in req:
        v = req["auto_save_imports"]
        if not isinstance(v, bool):
            raise bad_request("“导入时自动保存”须为开或关")
        cur["auto_save_imports"] = v
        cur.pop("choice_needed", None)       # 用户自己选过了
        with _LOCK:
            try:
                library_dir().mkdir(parents=True, exist_ok=True)
                _atomic_write(_prefs_file(), json.dumps(cur, ensure_ascii=False).encode("utf-8"))
            except OSError as e:
                raise InputError(f"设置没存上（{library_dir()}）：{e}")
    return cur


def _same_content(ds: Dataset) -> Optional[Dict[str, Any]]:
    """库里列名、数据完全相同的一份（导入时自动保存用来查重）。先按行数、字节数、列名筛，再逐字比较数据文件。"""
    body = dataset_csv(ds)
    size = len(body.encode("utf-8"))
    cols = [c for c in ds.columns]
    with _LOCK:
        for m in _all_meta():
            if m.get("rows") != ds.rows or m.get("bytes") != size:
                continue
            if [c.get("name") for c in m.get("columns") or [] if isinstance(c, dict)] != cols:
                continue
            csv_f, _ = _paths(m["id"])
            try:
                if securestore.read_text(csv_f) == body:
                    return m
            except (OSError, UnicodeDecodeError):
                continue
    return None


def auto_save_import(ds: Dataset, want: Optional[bool] = None) -> Dict[str, Any]:
    """导入以后按设置自动存进“我的数据集”。返回 {auto, saved（条目或 None）, error（没存成时的原因）}；
    保存失败不影响导入本身。"""
    if not (get_prefs()["auto_save_imports"] if want is None else want):
        return {"auto": False, "saved": None, "error": None}
    if (ds.meta or {}).get("library_id"):
        return {"auto": True, "saved": None, "error": None}
    try:
        same = _same_content(ds)
        if same is not None:   # 同一个文件导入第二次：不再另存一份，这份就当作库里那份
            ds.meta["library_id"] = same["id"]
            return {"auto": True, "saved": _public(same), "duplicate": True, "error": None}
    except (OSError, ValueError, securestore.LockedError):
        pass   # 查重失败不影响保存
    try:
        return {"auto": True, "saved": save_dataset(ds), "error": None}
    except InputError as e:
        return {"auto": True, "saved": None, "error": str(e)}
    except securestore.LockedError:
        return {"auto": True, "saved": None, "error": "数据已加密，请先登录再保存"}


def unsaved_datasets() -> List[Dict[str, Any]]:
    """内存里还没存进“我的数据集”的数据集（示例和内置数据集每次都能重新载入，不算）。"""
    out = []
    for d in STORE.list():
        if reloadable(d.get("meta")):        # 已保存，或示例 / 内置 / 公开数据集（随时能重新放入）
            continue
        out.append({"id": d["id"], "name": d["name"], "source": d["source"]})
    return out


def unsaved_api(req: Dict[str, Any] = None) -> Dict[str, Any]:
    return {"unsaved": unsaved_datasets()}


def evicted_api(req: Dict[str, Any] = None) -> Dict[str, Any]:
    """{ids: [...]} → 其中为腾内存移走的数据集 {evicted: [{id, name, where}]}（用户自己删掉的不在里面）。"""
    ids = (req or {}).get("ids")
    return {"evicted": [{k: e[k] for k in ("id", "name", "where")} for e in STORE.evictions(ids)],
            "capacity": STORE.capacity()}


ROUTES = {
    "/api/library/list": list_api,
    "/api/library/save": save_api,
    "/api/library/delete": delete_api,
    "/api/library/rename": rename_api,
    "/api/library/load": load_api,
    "/api/library/export": export_api,
    "/api/library/regenerate": regenerate_api,
    "/api/library/prefs": prefs_api,
    "/api/library/unsaved": unsaved_api,
    "/api/data/evicted": evicted_api,
}


# 数据页“示例数据”的移除 / 放回（实现在 samples.py；放在这里是因为 server.py 已经合并本模块的 ROUTES）
def _examples_route(fn_name: str):
    def call(req: Dict[str, Any] = None) -> Dict[str, Any]:
        from . import samples
        return getattr(samples, fn_name)(req or {})
    call.__name__ = fn_name
    return call


ROUTES.update({
    "/api/data/examples/status": _examples_route("examples_status_api"),
    "/api/data/examples/hide": _examples_route("hide_example_api"),
    "/api/data/examples/hide_all": _examples_route("hide_all_examples_api"),
    "/api/data/examples/restore": _examples_route("restore_examples_api"),
})
