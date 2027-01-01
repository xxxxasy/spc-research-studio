"""数据中心“用代码处理数据”和 AI 助手 run_data_code 的接口：把选中的数据集交给受限的子进程里的 Python 代码
（spc_lab/sandbox/datacode.py），代码用 save_dataset 存的结果变成新的数据集；原来的数据集一点不改。

每次运行（网页上的和 AI 的）都记一条：代码原文、输入是哪几份（名称、行列数、内容的校验值）、谁运行的、
打印的文字、结果是哪几份新数据集、出错时的原因。记录存在本机（code_runs.json，最多 MAX_RUNS 条），
网页上能看到、能放回代码框重新运行、能下载成一个独立的 .py 文件在别处复现。
新数据集的 meta.code_run 里也带着代码，存进“我的数据集”以后照样能查到它是怎么来的。

AI 能不能写代码：默认可以（代码只在受限的子进程里处理数据，见 datacode.py 的说明）；用户可以在
网页上关掉（code_settings），关掉以后 run_data_code 直接返回说明、不运行。
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from typing import Any, Dict, List, Optional

import numpy as np

from ..sandbox import datacode as DC
from . import securestore
from .api import InputError
from .resources import PerAccount, user_home
from .store import STORE, DataError

MAX_INPUTS = 8
MAX_RUNS = 50
MAX_NAME = 60

EXAMPLE = """# 例：去掉读数为 0 的行，把毫米换算成微米，再加一列 5 点移动平均
d = data[0]
x = d["直径"]
keep = np.isfinite(x) & (x != 0)
um = x[keep] * 1000
ma = np.convolve(um, np.ones(5) / 5, mode="same")
save_dataset("直径（微米）", {"直径_um": um, "移动平均": ma})
print("保留", int(keep.sum()), "行，去掉", int((~keep).sum()), "行")
"""


def _file():
    return user_home() / "code_runs.json"


def _settings_file():
    return user_home() / "ai_code.json"


class _Log:
    def __init__(self):
        self.lock = threading.Lock()
        self.runs: Optional[List[Dict[str, Any]]] = None
        self.n = 0

    def load(self) -> List[Dict[str, Any]]:
        if self.runs is None:
            try:
                data = json.loads(securestore.read_text(_file()))
                self.runs = [r for r in data.get("runs", []) if isinstance(r, dict)][-MAX_RUNS:]
                self.n = max([int(str(r.get("id", "r0"))[1:] or 0) for r in self.runs if str(r.get("id", "")).startswith("r")
                              and str(r.get("id"))[1:].isdigit()] + [0])
            except (OSError, ValueError, AttributeError):
                self.runs = []
        return self.runs

    def add(self, rec: Dict[str, Any]) -> Dict[str, Any]:
        with self.lock:
            runs = self.load()
            self.n += 1
            rec["id"] = f"r{self.n}"
            runs.append(rec)
            del runs[:-MAX_RUNS]
            try:
                f = _file()
                f.parent.mkdir(parents=True, exist_ok=True)
                securestore.write_json(f, {"runs": runs}, ensure_ascii=False)
            except OSError:
                pass
            return rec


LOG = PerAccount.of(_Log)


def ai_allowed() -> bool:
    try:
        v = json.loads(securestore.read_text(_settings_file()))
        return bool(v.get("allow_ai", True)) if isinstance(v, dict) else True
    except (OSError, ValueError):
        return True


def code_settings(req: Dict[str, Any] = None) -> Dict[str, Any]:
    """读 / 改“允许 AI 写代码处理数据”。req 里有 allow_ai 时改。"""
    req = req or {}
    if "allow_ai" in req:
        if not isinstance(req["allow_ai"], bool):
            raise InputError("allow_ai 须为 true 或 false")
        f = _settings_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        securestore.write_json(f, {"allow_ai": req["allow_ai"]})
    return {"allow_ai": ai_allowed(), "help": DC.HELP_LINE, "modules": list(DC.ALLOWED_MODULES),
            "limits": {"seconds": DC.LIMITS["wall_seconds"], "cpu_seconds": DC.LIMITS["cpu_seconds"],
                       "mem_mb": DC.LIMITS["mem_bytes"] // 1024 ** 2, "outputs": DC.MAX_OUTPUTS},
            "example": EXAMPLE}


def _sha(ds) -> str:
    h = hashlib.sha256()
    for k, v in ds.columns.items():
        h.update(str(k).encode("utf-8") + b"\0")
        if isinstance(v, np.ndarray):
            h.update(np.ascontiguousarray(v, dtype=float).tobytes())
        else:
            h.update("\x1f".join(v).encode("utf-8"))
    return h.hexdigest()[:16]


def _inputs(req: Dict[str, Any]):
    ids = req.get("datasets")
    if ids is None:
        ids = []
    if isinstance(ids, str):
        ids = [ids]
    if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
        raise InputError("datasets 须为数据集编号的列表，例如 [\"d1\", \"d2\"]", field="datasets")
    if len(ids) > MAX_INPUTS:
        raise InputError(f"一次最多用 {MAX_INPUTS} 份数据集", field="datasets")
    out = []
    for i in ids:
        try:
            ds = STORE.get(i)
        except DataError as e:
            raise InputError(str(e), field="datasets") from None
        cols = {k: (v.copy() if isinstance(v, np.ndarray) else list(v)) for k, v in ds.columns.items()}   # 副本
        out.append((ds, cols))
    return out


def _brief_error(res: Dict[str, Any]) -> str:
    return "；".join(res.get("errors") or ["代码没有运行成功"])


def code_run(req: Dict[str, Any]) -> Dict[str, Any]:
    """运行一段处理数据的代码。req：code、datasets（输入数据集编号的列表，可以为空）、by（user / ai）、
    new_name（可选：新数据集名称的前缀）。代码里用 save_dataset 存的每份结果都新建一份数据集。"""
    code = req.get("code")
    if not isinstance(code, str) or not code.strip():
        raise InputError("请填写代码", field="code")
    by = "ai" if req.get("by") == "ai" else "user"
    prefix = str(req.get("new_name") or "").strip()[:MAX_NAME]
    got = _inputs(req)
    # 同名的两份输入：后一份的名称加上编号，免得 data["名称"] 取错
    names: List[str] = []
    for ds, _ in got:
        n = ds.name
        if n in names:
            n = f"{ds.name}（{ds.id}）"
        names.append(n)
    inputs = [(names[i], cols) for i, (_, cols) in enumerate(got)]
    t0 = time.time()
    res = DC.run(code, inputs)
    rec: Dict[str, Any] = {"time": t0, "by": by, "code": code,
                           "inputs": [{"id": ds.id, "name": names[i], "rows": ds.rows, "cols": len(ds.columns), "sha": _sha(ds)}
                                      for i, (ds, _) in enumerate(got)],
                           "ok": bool(res.get("ok")), "printed": (res.get("printed") or "")[:4000],
                           "errors": res.get("errors") or [], "seconds": res.get("seconds"),
                           "isolation": res.get("isolation") or {}, "outputs": []}
    made = []
    if res.get("ok"):
        outs = res.get("outputs") or []
        try:
            STORE.check_room([(len(next(iter(o["columns"].values()))), len(o["columns"])) for o in outs])
        except DataError as e:
            res = {**res, "ok": False, "errors": [str(e)]}
            rec.update(ok=False, errors=[str(e)])
            outs = []
        except AttributeError:
            pass
        for o in outs:
            name = (f"{prefix}：{o['name']}" if prefix else o["name"])[:80]
            try:
                ds = STORE.add(name, o["columns"], "code",
                               meta={"code_run": {"by": by, "inputs": [x["name"] for x in rec["inputs"]], "code": code,
                                                  "time": t0}})
            except DataError as e:
                rec.update(ok=False)
                rec["errors"] = rec["errors"] + [f"「{name}」没能存成数据集：{e}"]
                continue
            made.append(ds.info())
            rec["outputs"].append({"id": ds.id, "name": ds.name, "rows": ds.rows, "cols": len(ds.columns)})
    rec = LOG.add(rec)
    for d in made:
        try:
            STORE.get(d["id"]).meta["code_run"]["run"] = rec["id"]
        except (DataError, KeyError, TypeError):
            pass
    return {"ok": rec["ok"], "run": rec["id"], "datasets_made": [{k: d[k] for k in ("id", "name", "rows", "cols", "columns")}
                                                               for d in made],
            "printed": res.get("printed") or "", "result": res.get("result"), "warnings": res.get("warnings") or [],
            "errors": rec["errors"], "traceback": res.get("traceback") or "", "detail": res.get("detail") or "",
            "seconds": res.get("seconds"),
            "isolation": rec["isolation"], "stage": res.get("stage"), "datasets": STORE.list()}


def code_runs(req: Dict[str, Any] = None) -> Dict[str, Any]:
    """最近的运行记录（新的在前）。"""
    with LOG.lock:
        runs = list(LOG.load())
    return {"runs": [{k: r.get(k) for k in ("id", "time", "by", "code", "inputs", "ok", "printed", "errors", "outputs",
                                            "seconds", "isolation")} for r in reversed(runs)]}


def _find(run_id: Any) -> Dict[str, Any]:
    with LOG.lock:
        for r in LOG.load():
            if r.get("id") == run_id:
                return dict(r)
    raise InputError(f"找不到运行记录 {run_id}", field="run")


SCRIPT_HEAD = """# -*- coding: utf-8 -*-
# SPC 科研控制台“用代码处理数据”的一次运行，导出成可以单独运行的脚本（{when}，{who}运行）。
#
# 复现步骤：
# 1. 在控制台“数据”页把下面这几份输入数据集导出成 CSV（数据集预览里的“导出 CSV”），改成右边的文件名，和这个文件放在同一个文件夹；
{files}
# 2. 装好 numpy，运行 python 这个文件.py。结果会写成同一文件夹里的 CSV（每个 save_dataset 一个文件）。
# 输入数据的校验值（和控制台里算的相同时，说明数据没变）：
{shas}
import csv
import math
import numpy as np

INPUTS = {inputs}


def _read(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    head, body = rows[0], rows[1:]
    cols = {{}}
    for j, h in enumerate(head):
        vals = [r[j] if j < len(r) else "" for r in body]
        try:
            cols[h] = np.array([float(v) if v.strip() != "" else np.nan for v in vals])
        except ValueError:
            cols[h] = vals
    return cols


class _Data(dict):
    def __getitem__(self, k):
        if isinstance(k, int):
            k = list(self.keys())[k]
        return dict.__getitem__(self, k)


data = _Data((name, _read(fn)) for name, fn in INPUTS)
result = None


def save_dataset(name, columns):
    keys = list(columns)
    vals = [list(columns[k]) for k in keys]
    fn = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(name)) + ".csv"
    with open(fn, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(keys)
        for row in zip(*vals):
            w.writerow(["" if (isinstance(v, float) and math.isnan(v)) else v for v in row])
    print("已写出", fn)


# ===================== 下面是当时运行的代码（原样） =====================
"""


def _comment(v: Any) -> str:
    """放进注释的文字：一律写成 repr，并去掉换行等控制字符（数据集名称可能来自导入的文件，不能让它变成代码）。"""
    return "".join(ch for ch in repr(str(v)) if ch >= " " and ch not in "\u2028\u2029")[:200]


def code_export(req: Dict[str, Any]) -> Dict[str, Any]:
    """把一次运行导出成独立的 .py 文件（文字），在别处用 CSV 复现。代码原样放进去；数据集名称只出现在注释（repr）
    和 INPUTS（json）里，不会变成可执行的代码。"""
    r = _find(req.get("run"))
    files = []
    for i, x in enumerate(r.get("inputs") or []):
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(x["name"]))[:60] or f"input{i + 1}"
        files.append((str(x["name"]), f"{safe}.csv", x))
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(r.get("time") or 0)))
    head = SCRIPT_HEAD.format(
        when=when, who="AI 助手" if r.get("by") == "ai" else "用户",
        files="\n".join(f"#    - {_comment(n)}（{int(x.get('rows') or 0)} 行 × {int(x.get('cols') or 0)} 列）→ {_comment(fn)}"
                        for n, fn, x in files) or "#    （这次运行没有输入数据）",
        shas="\n".join(f"#    - {_comment(n)}：{_comment(x.get('sha', ''))}" for n, fn, x in files) or "#    （无）",
        inputs=json.dumps([(n, fn) for n, fn, _ in files], ensure_ascii=True))
    text = head + r["code"].rstrip() + "\n\nif result is not None:\n    print(\"result =\", result)\n"
    return {"filename": f"代码处理-{r['id']}.py", "text": text}


def ai_tool(a: Dict[str, Any]) -> Dict[str, Any]:
    """AI 助手的 run_data_code：和网页上“运行代码”是同一个接口，by 固定为 ai。
    用户这一问没有允许查看原始数据行时，打印的文字只显示在页面上、不交给模型（打印出来的往往就是原始数值）；
    result 里的长列表照常由 assistant 去掉。没运行成功时报错（这一步在回答下面标成出错），说明里带原因和出错的行。"""
    if not ai_allowed():
        raise InputError("用户在“数据”页关掉了“允许 AI 写代码处理数据”，这次没有运行。请改用现成的功能，"
                         "或请用户打开这个开关。")
    from .assistant import _RAW
    raw = _RAW.get()
    r = code_run({"code": a.get("code"), "datasets": a.get("datasets") or [], "new_name": a.get("new_name"), "by": "ai"})
    printed = r.get("printed") or ""
    if printed and not raw:
        printed = f"（打印了 {len(printed)} 个字，只显示在页面上：用户这次没有允许把原始数据发给你。请用 result 交回汇总数。）"
    if not r["ok"]:
        parts = ["代码没有运行成功，没有生成数据集：" + _brief_error(r)]
        if r.get("traceback"):
            parts.append("出错的位置：\n" + r["traceback"])
        if printed:
            parts.append("出错前打印的文字：\n" + printed[-3000:])
        parts.append(DC.HELP_LINE + f" 只能 import：{'、'.join(DC.ALLOWED_MODULES)}。")
        raise InputError("\n".join(parts))
    out: Dict[str, Any] = {"ok": True, "run": r["run"], "datasets_made": r["datasets_made"]}
    if printed:
        out["printed"] = printed
    for k in ("result", "warnings"):
        if r.get(k) not in (None, [], ""):
            out[k] = r[k]
    out["next"] = ("新数据集已经在数据集列表里，可以把编号直接交给控制图、校准和 ARL 等功能。" if r["datasets_made"]
                   else "这次没有用 save_dataset 存新数据集。")
    return out
