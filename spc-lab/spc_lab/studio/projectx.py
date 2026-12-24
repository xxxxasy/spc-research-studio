"""“项目导出”模块的服务器端：项目文件里补存的内容（方法设计、论文初稿）、整个项目的压缩包、使用指南。

接口（都只在本机运行，不联网）
  POST /api/project/extras          → {methods, papers}：方法设计页保存的自定义统计量（完整定义）和论文初稿，网页写进项目文件
  POST /api/project/restore_extras  {methods, papers, allow_code} → 放回上面两样；用代码写的统计量只有 allow_code 为真时才放回
  POST /api/project/zip             {project, figures, lang, allow_code} → 整个项目的 ZIP：代码、数据、图表、设置（含随机种子）、
                                     论文初稿、README 和复现脚本（base64）。复现脚本只重放 REPLAY_ALLOW 里的纯计算接口；
                                     用代码写的统计量只有 allow_code 为真（网页列出名字、用户确认过）时才默认登记
  POST /api/guide/manual            {lang} → 使用手册（docs/使用手册.md）的 Markdown 原文，供“使用指南”页显示

用代码写的自定义统计量会在本机运行（custom_stat 的检查只是便利防护，不是安全沙箱），所以打开别人给的项目文件时
默认不放回这类统计量，网页先列出名字请用户确认（allow_code）。
"""
from __future__ import annotations

import base64
import binascii
import csv
import io
import json
import re
import secrets
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .api import InputError

MAX_FIGURES = 200
MAX_FIGURE_BYTES = 15 * 1024 * 1024
MAX_METHODS_RESTORE = 50
MAX_PAPERS_RESTORE = 20
MANUAL_NAME = "使用手册.md"
MANUAL_EN = "quickstart-en.md"   # 英文界面显示的英文简要指南（完整手册只有中文）
BIG_BODY = {"/api/project/zip": 200 * 1024 * 1024, "/api/project/restore_extras": 40 * 1024 * 1024}


# ---------------------------------------------------------------- 使用指南
def manual_path(name: str = MANUAL_NAME) -> Path:
    """docs/使用手册.md：源码仓库、桌面安装包（sys._MEIPASS/docs）和在线演示（SPC_LAB_RESOURCES/docs）都从这里找。"""
    from . import resources
    root = resources.resource_root()
    cands = []
    if root is not None:
        cands.append(Path(root) / "docs" / name)
    cands.append(Path(__file__).resolve().parents[3] / "docs" / name)   # 源码仓库
    for c in cands:
        if c.is_file():
            return c
    return cands[0]


def manual_api(req: Dict[str, Any] = None) -> Dict[str, Any]:
    lang = "zh"
    f = manual_path()
    if (req or {}).get("lang") == "en" and manual_path(MANUAL_EN).is_file():
        lang, f = "en", manual_path(MANUAL_EN)
    if not f.is_file():
        return {"found": False, "text": "", "name": MANUAL_NAME, "lang": "zh"}
    text = f.read_text(encoding="utf-8")
    return {"found": True, "text": text, "name": f.name, "lang": lang, "bytes": len(text.encode("utf-8"))}


# ---------------------------------------------------------------- 方法设计与论文初稿：存进项目、从项目放回
def _saved_methods() -> List[Dict[str, Any]]:
    from . import method_api
    try:
        return method_api._all_saved()
    except Exception:   # 读不了方法库时项目照样保存
        return []


def _saved_papers() -> List[Dict[str, Any]]:
    from . import paper
    out = []
    try:
        for p in paper.list_papers():
            try:
                out.append(paper.get_paper(p["id"]))
            except InputError:
                pass
    except Exception:
        return []
    return out


def extras_api(req: Dict[str, Any] = None) -> Dict[str, Any]:
    """项目文件里补存的内容：自定义统计量的完整定义（公式或代码、参数、初值）和全部论文初稿。"""
    return {"methods": _saved_methods(), "papers": _saved_papers()}


def _id_taken(mid: str) -> bool:
    from ..charts import REGISTRY
    from . import method_api
    return mid in REGISTRY or (method_api.methods_dir() / f"{mid}.json").exists()


def _fresh_id() -> str:
    while True:
        mid = "custom_" + secrets.token_hex(5)
        if not _id_taken(mid):
            return mid


def restore_methods(methods: Any, allow_code: bool = False) -> Dict[str, Any]:
    """把项目里的自定义统计量放回方法库。编号没被占用时沿用原编号（模拟页的控制图设置才对得上），
    同名的已经在库里就跳过；每个都按“保存”时一样重新验证。返回 {restored, skipped, errors, id_map}。"""
    from . import method_api
    from ..engine import custom_stat as cs
    if methods is None:
        methods = []
    if not isinstance(methods, list) or len(methods) > MAX_METHODS_RESTORE:
        raise InputError("项目里的自定义统计量数量不合理")
    restored, skipped, errors, id_map = [], [], [], {}
    for m in methods:
        if not isinstance(m, dict):
            continue
        name = str(m.get("name") or m.get("id") or "")[:80]
        try:
            if m.get("kind") == "code" and not allow_code:
                skipped.append({"name": name, "why": "code"})
                continue
            d = method_api._definition(m)
            with method_api._LOCK:
                saved = method_api._all_saved()
                by_id = {x["id"]: x for x in saved}
                by_name = {x["name"]: x for x in saved}
                old_id = str(m.get("id") or "")
                if old_id in by_id:
                    skipped.append({"name": name, "why": "exists"})
                    id_map[old_id] = old_id
                    continue
                if d["name"] in by_name:
                    skipped.append({"name": name, "why": "same_name"})
                    if old_id:
                        id_map[old_id] = by_name[d["name"]]["id"]
                    continue
                if len(saved) >= method_api.MAX_METHODS:
                    errors.append(f"{name}：自定义统计量已经存满")
                    continue
                res = cs.validate(d, dim=d["dim"], corr=0.5, n=300)
                if not res["ok"]:
                    errors.append(f"{name}：" + "；".join(res["errors"]))
                    continue
                # 项目文件不可信：编号只在格式正确、且控制图库里还没有这个编号时沿用（否则会顶掉库里已有的方法，
                # 多用户时还可能是别的账号登记的），其他情况一律换一个新编号，经 id_map 告诉调用方
                mid = old_id if method_api._ID_RE.match(old_id) and not _id_taken(old_id) else _fresh_id()
                now = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
                new = {**d, "id": mid, "params": res["params"], "needs_incontrol": res["needs_incontrol"],
                       "h_hi": res["h_hi"],
                       "ic_summary": {k: res["ic_summary"][k] for k in ("mean", "sd", "q95", "q99")},
                       "latex": res.get("latex"), "param_meta": method_api._param_meta(m.get("params")),
                       "created": str(m.get("created") or now)[:40], "updated": now, "from_project": True}
                if d["kind"] == "formula":
                    new["init"] = dict(d["init"])
                cs.register(new)
                method_api._atomic_write(method_api.methods_dir() / f"{mid}.json", new)
            restored.append(name)
            if old_id:
                id_map[old_id] = mid
        except (InputError, ValueError, TypeError, KeyError) as e:
            errors.append(f"{name}：{e}")
        except Exception as e:   # custom_stat 自己的错误类型
            errors.append(f"{name}：{e}")
    return {"restored": restored, "skipped": skipped, "errors": errors, "id_map": id_map}


def restore_papers(papers: Any) -> Dict[str, Any]:
    """把项目里的论文初稿放回；同一篇（编号相同）已经在就跳过，其余另存为新的一篇。"""
    from . import paper
    if papers is None:
        papers = []
    if not isinstance(papers, list) or len(papers) > MAX_PAPERS_RESTORE:
        raise InputError("项目里的论文初稿数量不合理")
    have = {p["id"] for p in paper.list_papers()}
    restored, skipped, errors = [], [], []
    for p in papers:
        if not isinstance(p, dict):
            continue
        title = str(p.get("title") or "")[:120]
        if p.get("id") in have:
            skipped.append(title)
            continue
        try:
            clean = {k: v for k, v in p.items() if k not in ("id", "created", "updated")}
            saved, _notes = paper.save_paper(clean)
            restored.append(saved.get("title") or title)
        except (InputError, ValueError, TypeError) as e:
            errors.append(f"{title}：{e}")
    return {"restored": restored, "skipped": skipped, "errors": errors}


def restore_extras_api(req: Dict[str, Any]) -> Dict[str, Any]:
    m = restore_methods(req.get("methods"), allow_code=req.get("allow_code") is True)
    p = restore_papers(req.get("papers"))
    return {"methods": m, "papers": p}


# ---------------------------------------------------------------- 复现脚本能重放哪些计算
# 项目文件里的 calls（各页最近一次计算的请求）可能来自别人发来的项目，不可信：复现脚本只重放下面这些纯计算接口
# （读内存里的数据、算出结果），不重放导入插件、写文件、桌面保存或打开、AI、设置、删除、联网下载等任何别的接口。
REPLAY_ALLOW = frozenset({
    "/api/path", "/api/arl", "/api/arl_estimated", "/api/compare", "/api/diagram", "/api/optimize",
    "/api/stats/alarm", "/api/stats/attribute", "/api/stats/capability", "/api/stats/capability_nonnormal",
    "/api/stats/chart", "/api/stats/forecast", "/api/stats/gage", "/api/stats/gage_linearity", "/api/stats/gage_nested",
    "/api/stats/gage_type1", "/api/stats/glm", "/api/stats/normality", "/api/stats/rational", "/api/stats/rules_arl",
    "/api/stats/sixpack", "/api/stats/t2", "/api/stats/test", "/api/stats/tolerance",
})


def replay_allowed(url: Any) -> bool:
    return isinstance(url, str) and url in REPLAY_ALLOW


def code_method_names(methods: Any) -> List[str]:
    """项目里用 Python 代码写的自定义统计量的名字（这类统计量登记后会在本机运行代码）。"""
    if not isinstance(methods, list):
        return []
    return [str(m.get("name") or m.get("id") or "?")[:80] for m in methods[:MAX_METHODS_RESTORE]
            if isinstance(m, dict) and m.get("kind") == "code"]


def replay_plan(calls: Any) -> Dict[str, List[str]]:
    """把项目里记录的计算分成“会重放”和“不重放”两组（给网页显示、给复现脚本用）。"""
    run, skip = [], []
    for url in sorted(calls) if isinstance(calls, dict) else []:
        (run if replay_allowed(url) and isinstance(calls[url], dict) else skip).append(str(url)[:120])
    return {"run": run, "skip": skip}


# ---------------------------------------------------------------- 整个项目的压缩包
def _safe(s: Any, fallback: str = "file", limit: int = 80) -> str:
    t = re.sub(r'[\\/:：*?"<>|\x00-\x1f\s]+', "_", str(s or "")).strip("._")
    return (t or fallback)[:limit]


def _uniq(name: str, used: set) -> str:
    if name not in used:
        used.add(name)
        return name
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    k = 2
    while f"{stem}_{k}{'.' + ext if ext else ''}" in used:
        k += 1
    out = f"{stem}_{k}{'.' + ext if ext else ''}"
    used.add(out)
    return out


def _dataset_csv(d: Dict[str, Any]) -> str:
    cols = [c for c in (d.get("columns") or []) if isinstance(c, dict) and isinstance(c.get("values"), list)]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow([str(c.get("name")) for c in cols])
    n = max((len(c["values"]) for c in cols), default=0)
    for i in range(n):
        row = []
        for c in cols:
            v = c["values"][i] if i < len(c["values"]) else None
            row.append("" if v is None else (repr(v) if isinstance(v, float) else str(v)))
        w.writerow(row)
    return "﻿" + buf.getvalue()


def find_seeds(obj: Any, path: str = "", out: Optional[List[str]] = None, depth: int = 0) -> List[str]:
    """在设置里找随机种子（键名 seed / seeds / random_seed，或网页输入框编号里带 Seed / seed 的）。"""
    out = [] if out is None else out
    if depth > 10 or len(out) >= 200:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{path}.{k}" if path else str(k)
            key = str(k)
            if re.fullmatch(r"(seed|seeds|random_seed)", key, re.I) and isinstance(v, (int, float)) and not isinstance(v, bool):
                out.append(f"{p} = {v:g}")
            elif re.search(r"seed", key, re.I) and isinstance(v, dict) and "v" in v and str(v["v"]).strip():
                out.append(f"{p} = {v['v']}")      # 网页输入框：forms.<编号> = {v: 值}
            elif isinstance(v, (dict, list)):
                find_seeds(v, p, out, depth + 1)
    elif isinstance(obj, list) and len(obj) <= 500:
        for i, v in enumerate(obj):
            find_seeds(v, f"{path}[{i}]", out, depth + 1)
    return out


REPRODUCE_PY = '''"""重新运行项目里各页最近一次的计算，结果写进 results/ 文件夹。

用法（需要装好 spc-lab：在 SPC 科研控制台的源码目录 spc-lab 里运行 pip install -e .）：
    python code/reproduce.py              （默认不运行用 Python 代码写的统计量）
    python code/reproduce.py --allow-code （确认来源可信后，连代码写的统计量一起登记并重算）

脚本把 project.spcproj.json 里的数据集放回一个临时的控制台，再按记录下来的设置（含随机种子）逐个重算。
同样的随机种子得到同样的结果。用到的自定义统计量也会先登记（只放在本文件夹的 .spc-lab-home 里，不碰你电脑上的设置）。
只重放纯计算功能（控制图、ARL、统计分析等），不会导入插件、写别的文件、联网或改设置。
"""
import json
import os
import sys
from pathlib import Path

# 导出时在控制台里确认过“运行代码写的统计量”才为 True
ALLOW_CODE_DEFAULT = __ALLOW_CODE__
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
os.environ.setdefault("SPC_LAB_HOME", str(ROOT / ".spc-lab-home"))


def remap(obj, mapping):
    if isinstance(obj, list):
        return [remap(x, mapping) for x in obj]
    if isinstance(obj, dict):
        return {k: (mapping.get(v, v) if k == "dataset" and isinstance(v, str) else remap(v, mapping)) for k, v in obj.items()}
    return obj


def remap_methods(obj, ids):
    """放回时换了编号的自定义统计量（custom_…）：把计算设置里引用旧编号的地方换成新编号。"""
    if isinstance(obj, list):
        return [remap_methods(x, ids) for x in obj]
    if isinstance(obj, dict):
        return {k: remap_methods(v, ids) for k, v in obj.items()}
    if isinstance(obj, str) and obj in ids:
        return ids[obj]
    return obj


def main():
    try:
        from spc_lab.studio import projectx, report, server
    except ImportError:
        sys.exit("没有找到 spc_lab：请先在控制台源码的 spc-lab 目录里运行 pip install -e .")
    allow = getattr(projectx, "REPLAY_ALLOW", None)
    if allow is None:
        sys.exit("这个版本的 spc_lab 太旧，不能安全地重放计算：请先更新 spc-lab 再运行。")
    allow_code = ALLOW_CODE_DEFAULT is True or "--allow-code" in sys.argv[1:]
    proj = json.loads((ROOT / "project.spcproj.json").read_text("utf-8"))
    extras = proj.get("extras") or {}
    ids = {}
    if extras.get("methods"):
        code = projectx.code_method_names(extras["methods"])
        if code and not allow_code:
            print("下面这些自定义统计量是用 Python 代码写的，登记后会在你的电脑上运行代码，默认不登记（用到它们的计算会出错或跳过）：")
            for n in code:
                print("  -", n)
            print("确认项目来源可信后，用 python code/reproduce.py --allow-code 再运行。")
        r = projectx.restore_methods(extras["methods"], allow_code=allow_code)
        ids = {k: v for k, v in r["id_map"].items() if k != v}
        for e in r["errors"]:
            print("自定义统计量没能登记：", e)
    r = report.project_import({"format": proj["format"], "version": proj["version"], "datasets": proj.get("datasets") or []})
    mapping = r["mapping"]
    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    calls = proj.get("calls") or {}
    if not calls:
        print("项目里没有记录到计算设置：先在控制台里算一次，再保存项目。")
    for url, call in sorted(calls.items()):
        if url not in allow or not isinstance(call, dict):
            print("跳过（不是纯计算功能，复现脚本不重放）：", url)
            continue
        handler = server.ROUTES.get(url)
        if handler is None:
            print("跳过（这个版本没有这个功能）：", url)
            continue
        request = call.get("request") or {}
        if not isinstance(request, dict):
            print("跳过（记录的设置格式不对）：", url)
            continue
        req = remap_methods(remap(request, mapping), ids)
        try:
            res, status = handler(req), "完成"
        except Exception as e:  # 单个计算出错不影响其他
            res, status = {"error": str(e)}, "出错"
        name = url.strip("/").replace("/", "_")
        (out / (name + ".json")).write_text(json.dumps({"api": url, "request": req, "result": res},
                                                       ensure_ascii=False, indent=1, default=str), "utf-8")
        print(status, url, "→ results/" + name + ".json")


if __name__ == "__main__":
    main()
'''


def _readme(lang: str, proj: Dict[str, Any], listing: List[str], seeds: List[str], errors: List[str]) -> str:
    when = str(proj.get("saved") or time.strftime("%Y-%m-%dT%H:%M:%S"))
    n_ds = len(proj.get("datasets") or [])
    if lang == "en":
        lines = [
            "# SPC Research Console project", "",
            f"Exported: {when}", f"Datasets: {n_ds}", "",
            "## What is inside", "",
            "- `project.spcproj.json`: the project file. Open it in the console with Open project to restore data, page settings (with random seeds), method design, causal graph, simulation settings, report and paper drafts.",
            "- `data/`: every dataset as CSV (UTF-8 with BOM, opens in Excel); `data/datasets.json` lists sources and notes.",
            "- `figures/`: every chart currently shown in the console, as SVG (vector, editable) and PNG.",
            "- `settings/`: page settings, the last computation of each page and the random seeds.",
            "- `code/`: custom statistics (formula or Python code), the causal model, the diagram text, the method roadmap (`roadmap.json` and an editable `roadmap.drawio`), and `reproduce.py`, which reruns the recorded computations with the same seeds.",
            "- `paper/`: paper drafts: `<title>.md` for reading, and per paper a LaTeX project for Overleaf (`latex/`), Pandoc Markdown (`markdown/`) and a Word file; `<title>.json` restores the draft.",
            "", "## Random seeds", "",
        ]
        lines += [f"- {s}" for s in seeds] or ["- (no random seed found in the settings; check the pages)"]
        lines += ["", "## Reproduce", "", "Install spc-lab (`pip install -e .` in the console's spc-lab folder), then run `python code/reproduce.py`; results go to `results/`.",
                  "The script only replays pure computations (control charts, ARL, statistical analyses); it never imports plugins, writes other files or uses the network. Statistics written as Python code are not run unless you confirmed it when exporting or add `--allow-code`."]
        if errors:
            lines += ["", "## Not exported", ""] + [f"- {e}" for e in errors]
        lines += ["", "## Files", ""] + [f"- `{f}`" for f in listing]
    else:
        lines = [
            "# SPC 科研控制台项目", "",
            f"导出时间：{when}", f"数据集：{n_ds} 份", "",
            "## 里面有什么", "",
            "- `project.spcproj.json`：项目文件。在控制台里点“打开项目”选它，就能恢复数据、各页设置（含随机种子）、方法设计、因果图、模拟设置、报告和论文初稿。",
            "- `data/`：每份数据集一个 CSV（UTF-8 带 BOM，Excel 可直接打开）；`data/datasets.json` 记着来源和说明。",
            "- `figures/`：控制台里现在显示的每张图，SVG（矢量，可编辑）和 PNG 各一份。",
            "- `settings/`：各页的设置、每页最近一次计算的设置和全部随机种子。",
            "- `code/`：自定义统计量（公式或 Python 代码）、因果模型、流程图的文字、方法设计页的技术路线图（`roadmap.json` 和可编辑的 `roadmap.drawio`），以及复现脚本 `reproduce.py`（按记录的设置和随机种子重算）。",
            "- `paper/`：论文初稿。`标题.md` 方便直接阅读；每篇另有一个文件夹，内含 LaTeX 项目（`latex/`，可上传 Overleaf）、Pandoc 风格的 Markdown（`markdown/`）和 Word 文件；`标题.json` 用来恢复草稿。",
            "", "## 随机种子", "",
        ]
        lines += [f"- {s}" for s in seeds] or ["- （设置里没有找到随机种子，请在各页核对）"]
        lines += ["", "## 怎么复现", "", "装好 spc-lab（在控制台源码的 spc-lab 目录里运行 `pip install -e .`），再运行 `python code/reproduce.py`，结果写进 `results/` 文件夹。也可以直接在控制台里“打开项目”，到各页点计算按钮重算。",
                  "复现脚本只重放纯计算（控制图、ARL、统计分析等），不会导入插件、写别的文件或联网。用 Python 代码写的统计量默认不运行：导出时确认过才会运行，或者确认来源可信后加 `--allow-code`。"]
        if errors:
            lines += ["", "## 没能导出的文件", ""] + [f"- {e}" for e in errors]
        lines += ["", "## 文件清单", ""] + [f"- `{f}`" for f in listing]
    return "\n".join(lines) + "\n"


def _method_code(m: Dict[str, Any], lang: str) -> Tuple[str, str]:
    """一个自定义统计量 → (文件扩展名, 内容)。代码写法存成 .py，公式写法存成 .txt；开头写名字、方向、参数。"""
    kind = m.get("kind")
    head = [f"{m.get('name') or m.get('id')}", f"id: {m.get('id')}", f"kind: {kind}", f"direction: {m.get('direction')}",
            f"dim: {m.get('dim')}"]
    params = m.get("params")
    if isinstance(params, list):
        for p in params:
            if isinstance(p, dict):
                head.append(f"param {p.get('name')} = {p.get('default')}")
    if m.get("description"):
        head.append(str(m.get("description")))
    if kind == "code":
        return ".py", "".join(f"# {h}\n" for h in head) + "\n" + str(m.get("text") or "")
    return ".txt", "".join(f"# {h}\n" for h in head) + "\n" + str(m.get("text") or "")


def _b64bytes(s: Any, what: str) -> bytes:
    if not isinstance(s, str):
        raise InputError(f"{what} 不是 base64 文字")
    try:
        data = base64.b64decode(s, validate=True)
    except (binascii.Error, ValueError):
        raise InputError(f"{what} 的 base64 不对")
    if len(data) > MAX_FIGURE_BYTES:
        raise InputError(f"{what} 太大")
    return data


def build_zip(req: Dict[str, Any]) -> Dict[str, Any]:
    proj = req.get("project")
    if not isinstance(proj, dict) or proj.get("format") != "spc-lab-project":
        raise InputError("缺少项目内容，请重新选择项目文件")
    lang = "en" if req.get("lang") == "en" else "zh"
    figs = req.get("figures") or []
    if not isinstance(figs, list) or len(figs) > MAX_FIGURES:
        raise InputError("图的数量不合理")
    used: set = set()
    files: List[Tuple[str, bytes]] = []
    errors: List[str] = []

    def add(name: str, data: Any) -> None:
        name = _uniq(name, used)
        files.append((name, data if isinstance(data, bytes) else str(data).encode("utf-8")))

    add("project.spcproj.json", json.dumps(proj, ensure_ascii=False))
    # 数据
    dss = proj.get("datasets") or []
    meta = []
    for d in dss if isinstance(dss, list) else []:
        if not isinstance(d, dict):
            continue
        fname = f"data/{_safe(d.get('name'), 'dataset')}.csv"
        try:
            add(fname, _dataset_csv(d))
        except (TypeError, ValueError) as e:
            errors.append(f"{fname}：{e}")
        meta.append({"file": fname, "name": d.get("name"), "id": d.get("id"), "source": d.get("source"), "meta": d.get("meta")})
    add("data/datasets.json", json.dumps(meta, ensure_ascii=False, indent=1))
    # 设置与随机种子
    settings = {k: proj.get(k) for k in ("app", "saved", "page", "forms", "hooks", "calls")}
    rep = proj.get("report") if isinstance(proj.get("report"), dict) else {}
    settings["report_settings"] = {k: rep.get(k) for k in ("title", "author", "dpi", "width", "appendix")}
    add("settings/settings.json", json.dumps(settings, ensure_ascii=False, indent=1))
    add("settings/last_computations.json", json.dumps(proj.get("calls") or {}, ensure_ascii=False, indent=1))
    seeds = find_seeds({"forms": proj.get("forms"), "calls": proj.get("calls"), "hooks": proj.get("hooks")})
    seeds += [f"datasets.{x['name']}.seed = {x['meta']['seed']}" for x in meta
              if isinstance(x.get("meta"), dict) and isinstance(x["meta"].get("seed"), (int, float))]
    add("settings/random_seeds.txt", "\n".join(seeds) + "\n" if seeds else "（没有找到随机种子）\n")
    # 代码
    extras = proj.get("extras") if isinstance(proj.get("extras"), dict) else {}
    for m in extras.get("methods") or []:
        if isinstance(m, dict):
            ext, body = _method_code(m, lang)
            add(f"code/custom_statistics/{_safe(m.get('name') or m.get('id'), 'statistic')}{ext}", body)
    forms = proj.get("forms") if isinstance(proj.get("forms"), dict) else {}
    hooks = proj.get("hooks") if isinstance(proj.get("hooks"), dict) else {}
    causal = (hooks.get("causal") or {}).get("text") if isinstance(hooks.get("causal"), dict) else None
    causal = causal or (forms.get("causalText") or {}).get("v")
    if isinstance(causal, str) and causal.strip():
        add("code/causal_model.txt", causal)
    diag = (forms.get("diagText") or {}).get("v")
    if isinstance(diag, str) and diag.strip():
        add("code/diagram.txt", diag)
    rm_state = hooks.get("roadmap")          # 方法设计页的技术路线图：原样存 JSON，另附一份 draw.io 文件
    if isinstance(rm_state, dict) and isinstance(rm_state.get("nodes"), list) and rm_state["nodes"]:
        try:
            from . import roadmap as _roadmap
            clean = _roadmap.clean_state(rm_state)
            add("code/roadmap.json", json.dumps(clean, ensure_ascii=False, indent=1))
            add("code/roadmap.drawio", _roadmap.to_drawio(clean))
        except (InputError, TypeError, ValueError, KeyError) as e:
            errors.append(f"code/roadmap.json：{e}")
    nn_state = hooks.get("nnarch")           # 神经网络结构页：结构 JSON、可编辑的 draw.io 图、PyTorch 与 numpy 代码
    if isinstance(nn_state, dict) and isinstance(nn_state.get("arch"), dict):
        try:
            from . import nnarch as _nnarch, nnarch_export as _nnx
            arch = _nnarch.normalize(nn_state["arch"])
            p = min(max(int(nn_state.get("p") or 1), 1), _nnarch.LIMITS["p"])
            spec = nn_state.get("chart_spec") if isinstance(nn_state.get("chart_spec"), dict) else None
            add("code/nn_architecture.json", json.dumps({"arch": arch, "p": p, "chart_spec": spec,
                                                         "calibration": nn_state.get("calibration")}, ensure_ascii=False, indent=1))
            info = _nnarch.infer(arch, p)
            add("code/nn_architecture.drawio", _nnx.to_drawio(_nnx.layout(info)))
            if not info["errors"]:
                train = {k: v for k, v in ((spec or {}).get("params") or {}).items() if k != "arch"}
                cal = nn_state.get("calibration") if isinstance(nn_state.get("calibration"), dict) else {}
                h = cal.get("h") if isinstance(cal.get("h"), (int, float)) else None
                add("code/nn_model_pytorch.py", _nnx.pytorch_code(info, train))
                add("code/nn_model_numpy.py", _nnx.numpy_code(info, train, h))
        except (TypeError, ValueError, KeyError) as e:
            errors.append(f"code/nn_architecture.json：{e}")
    add("code/reproduce.py", REPRODUCE_PY.replace("__ALLOW_CODE__", "True" if req.get("allow_code") is True else "False"))
    # 图
    for i, f in enumerate(figs):
        if not isinstance(f, dict):
            continue
        base = f"figures/{i + 1:02d}_{_safe(f.get('page'), 'page', 20)}_{_safe(f.get('title'), 'figure', 60)}"
        svg = f.get("svg")
        if isinstance(svg, str) and svg.strip():
            if len(svg) > MAX_FIGURE_BYTES:
                errors.append(f"{base}.svg：太大")
            else:
                add(base + ".svg", svg)
        if f.get("png"):
            try:
                add(base + ".png", _b64bytes(f["png"], base + ".png"))
            except InputError as e:
                errors.append(str(e))
    # 报告与论文初稿
    if rep.get("items"):
        add("report/report.json", json.dumps(rep, ensure_ascii=False, indent=1))
    papers = extras.get("papers") or []
    if papers:
        from . import paper as paper_mod
        try:
            cards = paper_mod.card_map()
        except Exception:
            cards = {}
        for p in papers:
            if not isinstance(p, dict):
                continue
            name = _safe(p.get("title"), "paper")
            try:
                clean, _ = paper_mod.clean_paper(p)
                md, _used, _warn = paper_mod.to_markdown(clean, cards)
                add(f"paper/{name}.md", md)
            except Exception as e:
                errors.append(f"paper/{name}.md：{e}")
            try:   # 可编辑的交付格式：LaTeX 项目（Overleaf）、Markdown（Pandoc）、Word
                pfiles, _pwarn = paper_mod.project_files(p, cards)
                for rel, data in pfiles:
                    add(f"paper/{name}/{rel}", data)
            except Exception as e:
                errors.append(f"paper/{name}/：{e}")
            add(f"paper/{name}.json", json.dumps(p, ensure_ascii=False, indent=1))
    listing = [n for n, _ in files]
    readme = _readme(lang, proj, ["README.md"] + listing, seeds, errors)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.md", readme)
        for n, data in files:
            z.writestr(n, data)
    data = buf.getvalue()
    stamp = time.strftime("%Y%m%d_%H%M%S")
    filename = (f"SPC_project_{stamp}.zip" if lang == "en" else f"SPC项目_{stamp}.zip")
    return {"filename": filename, "mime": "application/zip", "base64": base64.b64encode(data).decode("ascii"),
            "bytes": len(data), "files": ["README.md"] + listing, "seeds": seeds, "errors": errors}


def zip_api(req: Dict[str, Any]) -> Dict[str, Any]:
    return build_zip(req)


ROUTES = {
    "/api/project/extras": extras_api,
    "/api/project/restore_extras": restore_extras_api,
    "/api/project/zip": zip_api,
    "/api/guide/manual": manual_api,
}
