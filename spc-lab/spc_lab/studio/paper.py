"""论文导出：把控制台里的方法、模拟和实证结果整理成一篇论文草稿。

交付格式：LaTeX 项目（默认；压缩包可直接上传 Overleaf，含 main.tex、refs.bib、figures/，有中文时附 latexmkrc 指定 XeLaTeX）、
Pandoc 风格的 Markdown（压缩包）、Word（模板见 paper_docx.py，公式为原生 OMML，见 omml.py）。
PDF 只做打印预览（HTML，公式显示为 LaTeX 写法），不作交付稿。

数据模型（存成 $SPC_LAB_HOME/papers/<id>.json，先写临时文件再替换）::

    {"format": "spc-paper", "version": 1, "id": "p-…", "title", "author", "lang": "zh"|"en",
     "created", "updated",
     "chapters": [{"key": "abstract"|"intro"|"method"|"simulation"|"empirical"|"discussion"|"conclusion"|"references",
                   "title": "摘要", "blocks": [块, …]}, …],          # 固定 8 章，顺序不变
     "provenance": [{"id": "prov-…", "kind": "sweep"|"method"|"builtin"|"health"|"analysis"|"repro",
                     "label", "seed", "config_hash", "time", "detail"}]}

块（block）::

    {"type": "heading",   "text"}                                     小节标题
    {"type": "paragraph", "text"}                                     正文；行内公式写 $…$；
                                                                      交叉引用写 [[fig:键]] / [[tab:键]] / [[eq:键]]；
                                                                      引用文献写 [@键] 或 [@键1; @键2]
    {"type": "equation",  "key": "eq:…",  "latex"}                    独立公式（不含 $ 与环境）
    {"type": "figure",    "key": "fig:…", "caption", "svg"}           图（SVG 文字）
    {"type": "table",     "key": "tab:…", "caption", "headers", "rows", "note"}
    {"type": "citation",  "keys": [...]}                              一组文献引用（单独成段）
    任何块都可以带 "prov": 出处编号，导出时在题注或段末注明出处（运行种子、配置指纹、时间）。

图、表、公式按出现顺序自动编号；导出时 [[fig:键]] 换成“图 3”（LaTeX 里是 图~\\ref{fig:键}）。
引用键来自研究笔记本的文献卡片（notebook.cite_keys），refs.bib 只收正文里真正引用到的条目；
不在卡片里的键不会写进 refs.bib，并在 warnings 里列出。

只用标准库和 numpy；所有输入检查类型和长度，出错时抛 InputError（中文原因）。
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import secrets
import threading
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import notebook, report, securestore, svgsafe
from .api import InputError, bad_request

FORMAT = "spc-paper"
VERSION = 1
CHAPTERS: List[Tuple[str, str, str]] = [
    ("abstract", "摘要", "Abstract"), ("intro", "引言", "Introduction"), ("method", "方法", "Methodology"),
    ("simulation", "数值模拟", "Simulation study"), ("empirical", "实证分析", "Empirical analysis"),
    ("discussion", "讨论", "Discussion"), ("conclusion", "结论", "Conclusion"), ("references", "参考文献", "References"),
]
CHAPTER_KEYS = [k for k, _, _ in CHAPTERS]
BLOCK_TYPES = ("heading", "paragraph", "equation", "figure", "table", "citation")
MAX_PAPERS = 200
MAX_BLOCKS = 400              # 每章
MAX_TEXT = 40_000             # 每段
MAX_SVG = 6 * 1024 * 1024     # 每张图
MAX_FILE = 30 * 1024 * 1024   # 整个论文文件
MAX_ROWS, MAX_COLS = 300, 30
MAX_PROV = 300
_ID_RE = re.compile(r"^p-[0-9a-f]{8,24}$")
_KEY_RE = re.compile(r"^(fig|tab|eq):[A-Za-z0-9][A-Za-z0-9-]{0,47}$")
_CITE_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:_.\-]{0,79}$")
_REF_TOKEN = re.compile(r"\[\[(fig|tab|eq):([A-Za-z0-9][A-Za-z0-9-]{0,47})\]\]")
_CITE_TOKEN = re.compile(r"\[(@[^\[\]\n]{1,400})\]")
_lock = threading.RLock()

PREFIX = {"zh": {"fig": "图", "tab": "表", "eq": "式"}, "en": {"fig": "Figure", "tab": "Table", "eq": "Eq."}}


# ====================================================================== 文件
def _home() -> Path:
    from .resources import user_home   # 当前账号的数据目录（单用户时就是 SPC_LAB_HOME，默认 ~/.spc-lab）
    return user_home()


def papers_dir() -> Path:
    return _home() / "papers"


def _check_id(v: Any) -> str:
    if not isinstance(v, str) or not _ID_RE.match(v):
        raise InputError("论文编号格式不对")
    return v


def _file(pid: str) -> Path:
    return papers_dir() / f"{_check_id(pid)}.json"


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _atomic_write(f: Path, obj: Dict[str, Any]) -> None:
    body = json.dumps(obj, ensure_ascii=False, indent=1).encode("utf-8")
    if len(body) > MAX_FILE:
        raise InputError("论文文件超过 30 MB：请删掉一些图，或把大图换成更简单的 SVG")
    try:
        securestore.write_bytes(f, body)   # 先写临时文件再替换；登录并加密时写成密文
    except OSError as e:
        raise InputError(f"保存论文失败（{f}）：{e}")


def _read(f: Path) -> Optional[Dict[str, Any]]:
    try:
        d = json.loads(securestore.read_text(f))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and d.get("format") == FORMAT else None


# ====================================================================== 检查与清理
def _s(v: Any, n: int, keep_newlines: bool = True) -> str:
    if v is None:
        return ""
    if not isinstance(v, (str, int, float)) or isinstance(v, bool):
        raise InputError("文字字段须为字符串")
    s = str(v).replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    if not keep_newlines:
        s = " ".join(s.split())
    if len(s) > n:
        raise InputError(f"有一段文字超过 {n} 字的上限，请拆成几段")
    return s


def clean_svg(svg: Any) -> str:
    """论文里的一张图：按白名单重建（见 svgsafe.py，与网页的 sanitize.js 同一口径），只留第一个 <svg> 根元素。
    保存时、导出时（LaTeX / Markdown 的 figures/*.svg、打印预览）都经过这里。"""
    if svg in (None, ""):
        return ""
    if not isinstance(svg, str):
        raise InputError("图须为 SVG 文字")
    if len(svg.encode("utf-8")) > MAX_SVG:
        raise InputError("单张图的 SVG 超过 6 MB")
    s = svg.strip()
    body = re.sub(r"^(<\?xml[^>]*\?>\s*)?(<!--.*?-->\s*)*", "", s, flags=re.S)
    if not body.startswith("<svg"):
        raise InputError("图须为 SVG（以 <svg 开头）")
    out = svgsafe.svg_string(s)
    if not out:
        raise InputError("这张图的 SVG 读不出来：请在控制台里重新生成这张图再放进论文")
    return out


def _clean_key(v: Any, kind: str) -> str:
    if v in (None, ""):
        return ""
    if not isinstance(v, str) or not _KEY_RE.match(v) or not v.startswith(kind + ":"):
        raise InputError(f"编号键须写成 {kind}:名字（字母、数字、短横线）")
    return v


def _clean_cites(v: Any) -> List[str]:
    if v in (None, ""):
        return []
    if isinstance(v, str):
        v = [x.strip().lstrip("@") for x in re.split(r"[,;\s]+", v) if x.strip()]
    if not isinstance(v, list) or len(v) > 60:
        raise InputError("引用键须为列表（最多 60 个）")
    out = []
    for k in v:
        if not isinstance(k, str) or not _CITE_KEY_RE.match(k.lstrip("@")):
            raise InputError(f"引用键格式不对：{str(k)[:40]}")
        k = k.lstrip("@")
        if k not in out:
            out.append(k)
    return out


def _clean_block(b: Any) -> Dict[str, Any]:
    if not isinstance(b, dict):
        raise InputError("每个块须为对象")
    t = b.get("type")
    if t not in BLOCK_TYPES:
        raise InputError(f"块类型须为 {', '.join(BLOCK_TYPES)}")
    out: Dict[str, Any] = {"type": t}
    if t in ("heading", "paragraph"):
        out["text"] = _s(b.get("text"), 500 if t == "heading" else MAX_TEXT, keep_newlines=(t == "paragraph"))
    elif t == "equation":
        out["key"] = _clean_key(b.get("key"), "eq")
        out["latex"] = _s(b.get("latex"), 8000).strip().strip("$").strip()
    elif t == "figure":
        out["key"] = _clean_key(b.get("key"), "fig")
        out["caption"] = _s(b.get("caption"), 2000, keep_newlines=False)
        out["svg"] = clean_svg(b.get("svg"))
    elif t == "table":
        out["key"] = _clean_key(b.get("key"), "tab")
        out["caption"] = _s(b.get("caption"), 2000, keep_newlines=False)
        heads = b.get("headers") or []
        rows = b.get("rows") or []
        if not isinstance(heads, list) or not isinstance(rows, list):
            raise bad_request("表格的表头或行")
        if len(heads) > MAX_COLS or len(rows) > MAX_ROWS:
            raise InputError(f"表格最多 {MAX_ROWS} 行、{MAX_COLS} 列")
        out["headers"] = [_s(h, 300, False) for h in heads]
        clean_rows = []
        for r in rows:
            if not isinstance(r, list) or len(r) > MAX_COLS:
                raise InputError(f"表格每行须为列表，最多 {MAX_COLS} 列")
            clean_rows.append([_s(c if c is not None else "", 300, False) for c in r])
        out["rows"] = clean_rows
        out["note"] = _s(b.get("note"), 2000, keep_newlines=False)
    elif t == "citation":
        out["keys"] = _clean_cites(b.get("keys"))
    if b.get("prov"):
        if not isinstance(b["prov"], str) or not re.fullmatch(r"prov-[0-9a-f]{6,24}", b["prov"]):
            raise InputError("出处编号格式不对")
        out["prov"] = b["prov"]
    return out


def _clean_prov(p: Any) -> Dict[str, Any]:
    if not isinstance(p, dict) or not isinstance(p.get("id"), str) or not re.fullmatch(r"prov-[0-9a-f]{6,24}", p["id"]):
        raise InputError("出处记录格式不对")
    seed = p.get("seed")
    if seed is not None and (not isinstance(seed, int) or isinstance(seed, bool)):
        seed = None
    detail = p.get("detail") if isinstance(p.get("detail"), dict) else {}
    try:
        detail_s = json.dumps(detail, ensure_ascii=False)
    except (TypeError, ValueError):
        detail_s = "{}"
    if len(detail_s) > 20000:
        detail = {"note": "详细设置过长，已省略"}
    return {"id": p["id"], "kind": _s(p.get("kind"), 20, False), "label": _s(p.get("label"), 300, False),
            "seed": seed, "config_hash": _s(p.get("config_hash"), 64, False), "time": _s(p.get("time"), 40, False),
            "detail": detail}


def _dedupe_keys(chapters: List[Dict[str, Any]]) -> List[str]:
    """补齐缺失的编号键、把重复的键改名；返回提示。"""
    seen, notes, counters = set(), [], {"fig": 0, "tab": 0, "eq": 0}
    for ch in chapters:
        for b in ch["blocks"]:
            kind = {"figure": "fig", "table": "tab", "equation": "eq"}.get(b["type"])
            if not kind:
                continue
            counters[kind] += 1
            k = b.get("key") or f"{kind}:{ch['key']}-{counters[kind]}"
            if k in seen:
                base, n = k, 2
                while f"{base}-{n}" in seen:
                    n += 1
                notes.append(f"编号键 {k} 重复，第二个已改成 {base}-{n}")
                k = f"{base}-{n}"
            seen.add(k)
            b["key"] = k
    return notes


def clean_paper(d: Any) -> Tuple[Dict[str, Any], List[str]]:
    if not isinstance(d, dict):
        raise InputError("论文内容须为对象")
    lang = "en" if d.get("lang") == "en" else "zh"
    src = {c.get("key"): c for c in (d.get("chapters") or []) if isinstance(c, dict)}
    if d.get("chapters") is not None and not isinstance(d.get("chapters"), list):
        raise bad_request("章节列表")
    chapters = []
    for key, zh, en in CHAPTERS:
        c = src.get(key) or {}
        blocks = c.get("blocks") or []
        if not isinstance(blocks, list):
            raise bad_request("章节内容")
        if len(blocks) > MAX_BLOCKS:
            raise InputError(f"每章最多 {MAX_BLOCKS} 个块")
        title = _s(c.get("title"), 120, False) or (en if lang == "en" else zh)
        chapters.append({"key": key, "title": title, "blocks": [_clean_block(b) for b in blocks]})
    notes = _dedupe_keys(chapters)
    prov = d.get("provenance") or []
    if not isinstance(prov, list) or len(prov) > MAX_PROV:
        raise InputError(f"出处记录最多 {MAX_PROV} 条")
    provs, ids = [], set()
    for p in prov:
        cp = _clean_prov(p)
        if cp["id"] not in ids:
            provs.append(cp)
            ids.add(cp["id"])
    out = {"format": FORMAT, "version": VERSION, "title": _s(d.get("title"), 300, False) or "未命名论文",
           "author": _s(d.get("author"), 300, False), "lang": lang, "chapters": chapters, "provenance": provs}
    return out, notes


def empty_paper(title: str = "", lang: str = "zh") -> Dict[str, Any]:
    return clean_paper({"title": title or "未命名论文", "lang": lang})[0]


# ====================================================================== 增删查
def list_papers() -> List[Dict[str, Any]]:
    d = papers_dir()
    out = []
    if d.is_dir():
        for f in sorted(d.glob("p-*.json")):
            p = _read(f)
            if not p or not _ID_RE.match(str(p.get("id", ""))):
                continue
            nblocks = sum(len(c.get("blocks") or []) for c in p.get("chapters") or [])
            out.append({"id": p["id"], "title": p.get("title", ""), "updated": p.get("updated", ""),
                        "created": p.get("created", ""), "blocks": nblocks, "lang": p.get("lang", "zh")})
    out.sort(key=lambda x: x["updated"], reverse=True)
    return out


def get_paper(pid: str) -> Dict[str, Any]:
    p = _read(_file(pid))
    if not p:
        raise InputError("找不到这篇论文（可能已被删除）")
    return p


def save_paper(d: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    clean, notes = clean_paper(d)
    with _lock:
        pid = d.get("id")
        if pid:
            old = get_paper(pid)
            clean["id"], clean["created"] = old["id"], old.get("created") or _now()
        else:
            if len(list_papers()) >= MAX_PAPERS:
                raise InputError(f"最多保存 {MAX_PAPERS} 篇论文；请先删掉一些")
            clean["id"], clean["created"] = f"p-{secrets.token_hex(6)}", _now()
        clean["updated"] = _now()
        _atomic_write(_file(clean["id"]), clean)
    return clean, notes


def delete_paper(pid: str) -> bool:
    f = _file(pid)
    with _lock:
        try:
            f.unlink()
            return True
        except FileNotFoundError:
            return False
        except OSError as e:
            raise InputError(f"删除失败：{e}")


# ====================================================================== 编号与交叉引用
def numbering(paper: Dict[str, Any]) -> Dict[str, Any]:
    """{"labels": {键: {"kind","number","chapter"}}, "figures": n, "tables": n, "equations": n,
        "missing_refs": [...], "cited": [...]}"""
    labels: Dict[str, Dict[str, Any]] = {}
    count = {"fig": 0, "tab": 0, "eq": 0}
    for ch in paper["chapters"]:
        for b in ch["blocks"]:
            kind = {"figure": "fig", "table": "tab", "equation": "eq"}.get(b["type"])
            if kind and b.get("key"):
                count[kind] += 1
                labels[b["key"]] = {"kind": kind, "number": count[kind], "chapter": ch["key"]}
    missing, cited = [], []
    for ch in paper["chapters"]:
        for b in ch["blocks"]:
            for txt in _texts(b):
                for m in _REF_TOKEN.finditer(txt):
                    k = f"{m.group(1)}:{m.group(2)}"
                    if k not in labels and k not in missing:
                        missing.append(k)
            for k in _block_cites(b):
                if k not in cited:
                    cited.append(k)
    return {"labels": labels, "figures": count["fig"], "tables": count["tab"], "equations": count["eq"],
            "missing_refs": missing, "cited": cited}


def _texts(b: Dict[str, Any]) -> List[str]:
    if b["type"] in ("paragraph", "heading"):
        return [b.get("text", "")]
    if b["type"] in ("figure", "table"):
        return [b.get("caption", ""), b.get("note", "")]
    return []


def parse_cites(text: str) -> List[Tuple[int, int, List[str]]]:
    """找出 [@a; @b] 形式的引用：返回 (起点, 终点, 键列表)。"""
    out = []
    for m in _CITE_TOKEN.finditer(text or ""):
        parts = [x.strip() for x in re.split(r"[;,]", m.group(1))]
        keys = [x[1:] for x in parts if x.startswith("@") and _CITE_KEY_RE.match(x[1:] or "-")]
        if keys and len(keys) == len([x for x in parts if x]):
            out.append((m.start(), m.end(), keys))
    return out


def _block_cites(b: Dict[str, Any]) -> List[str]:
    if b["type"] == "citation":
        return list(b.get("keys") or [])
    out = []
    for t in _texts(b):
        for _, _, keys in parse_cites(t):
            out.extend(keys)
    return out


def _ref_word(kind: str, num: Optional[int], lang: str) -> str:
    w = PREFIX[lang][kind]
    if num is None:
        return f"{w} ??"
    if kind == "eq":
        return f"式 ({num})" if lang == "zh" else f"Eq. ({num})"
    return f"{w} {num}"


# ====================================================================== 出处
def config_hash(cfg: Any) -> str:
    try:
        s = json.dumps(cfg, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        s = str(cfg)
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:12]


def _prov_text(p: Optional[Dict[str, Any]], lang: str) -> str:
    if not p:
        return ""
    parts = []
    if p.get("label"):
        parts.append(p["label"])
    if p.get("seed") is not None:
        parts.append(("随机种子 " if lang == "zh" else "seed ") + str(p["seed"]))
    if p.get("config_hash"):
        parts.append(("配置指纹 " if lang == "zh" else "config ") + p["config_hash"])
    if p.get("time"):
        parts.append(p["time"])
    if not parts:
        return ""
    return ("（出处：" + "，".join(parts) + "）") if lang == "zh" else (" (Source: " + ", ".join(parts) + ")")


def _new_prov(kind: str, label: str, seed: Optional[int], cfg: Any, when: str = "", detail: Any = None) -> Dict[str, Any]:
    return {"id": f"prov-{secrets.token_hex(5)}", "kind": kind, "label": label, "seed": seed,
            "config_hash": config_hash(cfg), "time": when or _now(),
            "detail": detail if isinstance(detail, dict) else {}}


# ====================================================================== 自动填入
def _fmt(v: Any, nd: int = 2) -> str:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return "--"
    if x != x:
        return "--"
    return f"{x:.1f}" if abs(x) >= 100 else f"{x:.{nd}f}"


def _interp_lines(interp: Any, lang: str) -> Tuple[str, List[str], List[str]]:
    if not isinstance(interp, dict):
        return "", [], []
    d = interp.get(lang) or interp.get("zh") or {}
    if not isinstance(d, dict):
        return "", [], []
    head = str(d.get("headline") or "")
    finds = [str(x) for x in (d.get("findings") or []) if isinstance(x, (str, int, float))]
    cauts = [str(x) for x in (d.get("cautions") or []) if isinstance(x, (str, int, float))]
    return head, finds, cauts


def autofill_sweep(result: Any, svg: Any = None, lang: str = "zh", ran_at: str = "") -> Dict[str, Any]:
    """从“ARL 校准与扫描”的结果生成数值模拟章节的块：设置说明、ARL 表、ARL 曲线图、解读。"""
    if not isinstance(result, dict) or not isinstance(result.get("charts"), list) or not isinstance(result.get("deltas"), list) \
            or not result["charts"]:
        raise InputError("还没有“ARL 校准与扫描”的结果：请先在那一页运行一次扫描")
    charts, deltas = result["charts"], result["deltas"]
    for c in charts:
        if not isinstance(c, dict) or not isinstance(c.get("rows"), list) or len(c["rows"]) != len(deltas):
            raise InputError("扫描结果格式不对，请重新运行扫描")
    cfg = result.get("config") if isinstance(result.get("config"), dict) else {}
    seed = cfg.get("seed")
    seed = int(seed) if isinstance(seed, (int, float)) and not isinstance(seed, bool) else None
    h12 = config_hash(cfg or {k: result.get(k) for k in ("process", "deltas", "target_arl0", "method")})
    zh = lang != "en"
    target = result.get("target_arl0")
    sizes = result.get("sizes") or {}
    ced = result.get("metric") == "ced"
    key, sek = ("ced", "ced_se") if ced else ("arl", "se")
    label = "ARL 校准与偏移扫描" if zh else "ARL calibration and shift sweep"
    prov = _new_prov("sweep", label, seed, cfg, ran_at,
                     {"process": result.get("process"), "fault_type": result.get("fault_type"),
                      "target_arl0": target, "method": result.get("method"), "precision": result.get("precision"),
                      "n_oc": sizes.get("n_oc"), "seconds": result.get("seconds"),
                      "charts": [c.get("name") for c in charts]})
    tag = h12[:6]
    tkey, fkey = f"tab:sweep-{tag}", f"fig:sweep-{tag}"
    names = [str(c.get("name", "")) for c in charts]
    method = {"mc_bisect": ("蒙特卡洛二分", "Monte Carlo bisection"),
              "robbins_monro": ("Robbins–Monro 随机逼近", "Robbins–Monro stochastic approximation"),
              "markov_chain": ("马尔可夫链近似", "Markov-chain approximation")}.get(result.get("method"), (str(result.get("method")),) * 2)
    has_svg = bool(svg)
    ptxt = _prov_text(prov, lang)
    if zh:
        setup = (f"模拟设置：在控过程为 {result.get('process', '')}，故障类型为 {result.get('fault_type', '')}"
                 + (f"（从第 τ = {result.get('tau')} 个点开始）" if (result.get('tau') or 1) > 1 else "")
                 + f"。比较的控制图为 {'、'.join(names)}。各图先用{method[0]}把在控平均运行长度校准到 "
                 f"$\\mathrm{{ARL}}_0 = {_fmt(target, 0)}$（容差 ±{_fmt(result.get('tolerance'), 2)}），"
                 f"再在偏移 $\\delta \\in \\{{{', '.join(_fmt(d, 2) for d in deltas)}\\}}$ 上用共同随机数各重复 {sizes.get('n_oc', '--')} 次，"
                 f"估计{'条件检测延迟 CED' if ced else ' ARL'}及其蒙特卡洛标准误；结果见[[{tkey}]]" + (f"和[[{fkey}]]" if has_svg else "")
                 + f"。随机种子为 {seed if seed is not None else '--'}，同一种子可完全复现。" + ptxt)
    else:
        setup = (f"Simulation setup: the in-control process is {result.get('process', '')} and the fault type is {result.get('fault_type', '')}. "
                 f"The charts compared are {', '.join(names)}. Each chart was first calibrated by {method[1]} to "
                 f"$\\mathrm{{ARL}}_0 = {_fmt(target, 0)}$ (tolerance ±{_fmt(result.get('tolerance'), 2)}); "
                 f"{'conditional expected delays' if ced else 'ARLs'} and Monte Carlo standard errors were then estimated with "
                 f"{sizes.get('n_oc', '--')} paired replications at each shift. Results are in [[{tkey}]]" + (f" and [[{fkey}]]" if has_svg else "")
                 + f". The random seed is {seed if seed is not None else '--'}; the same seed reproduces the results exactly." + ptxt)
    headers = ["δ"] + names
    rows = [["h"] + [_fmt(c.get("h"), 4) for c in charts]]
    for fi, d in enumerate(deltas):
        vals = [c["rows"][fi].get(key) if isinstance(c["rows"][fi], dict) else None for c in charts]
        finite = [float(v) for v in vals if isinstance(v, (int, float))]
        best = min(finite) if finite and d != 0 and len(charts) > 1 else None
        cells = []
        for c, v in zip(charts, vals):
            se = c["rows"][fi].get(sek) if isinstance(c["rows"][fi], dict) else None
            cell = f"{_fmt(v)} ({_fmt(se)})"
            cells.append(f"**{cell}**" if best is not None and isinstance(v, (int, float)) and float(v) == best else cell)
        rows.append([_fmt(d, 2)] + cells)
    cap = (f"各控制图的 {'CED' if ced else 'ARL'}（ARL₀ 校准到 {_fmt(target, 0)}；括号内为蒙特卡洛标准误，加粗为该偏移下最小值）"
           if zh else f"{'CED' if ced else 'ARL'} of each chart (ARL₀ calibrated to {_fmt(target, 0)}; Monte Carlo SE in parentheses; bold = smallest at each shift)")
    blocks: List[Dict[str, Any]] = [
        {"type": "heading", "text": "ARL₀ 校准与偏移扫描" if zh else "ARL₀ calibration and shift sweep"},
        {"type": "paragraph", "text": setup, "prov": prov["id"]},
        {"type": "table", "key": tkey, "caption": cap, "headers": headers, "rows": rows,
         "note": ("δ = 0 一行为独立随机数复核的在控 ARL₀。" if zh else "The δ = 0 row re-estimates the in-control ARL₀ with independent random numbers."),
         "prov": prov["id"]},
    ]
    if has_svg:
        blocks.append({"type": "figure", "key": fkey, "svg": clean_svg(svg), "prov": prov["id"],
                       "caption": "各控制图的 ARL 曲线（ARL₀ 校准后）" if zh else "ARL curves of the charts after ARL₀ calibration"})
    head, finds, cauts = _interp_lines(result.get("interpretation"), lang)
    body = " ".join([x for x in [head] + finds if x])
    if body:
        blocks.append({"type": "paragraph", "text": body + ptxt, "prov": prov["id"]})
    if cauts:
        blocks.append({"type": "paragraph", "text": ("需要注意：" if zh else "Cautions: ") + " ".join(cauts), "prov": prov["id"]})
    return {"chapter": "simulation", "blocks": blocks, "provenance": prov}


def _unescape_text(s: str) -> str:
    """method_api.methods_text 里正文外的 \\% \\_ 等转义换回普通字符（公式里的不动）。"""
    out = []
    for is_math, seg in split_math(s):
        out.append(seg if is_math else re.sub(r"\\([%&#_])", r"\1", seg))
    return "".join(out)


def _latex_to_blocks(text: str, prefix: str) -> List[Dict[str, Any]]:
    blocks: List[Dict[str, Any]] = []
    n = 0
    for part in re.split(r"\n\s*\n", text or ""):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^\\(?:sub)*section\*?\{(.*)\}$", part)
        if m:
            blocks.append({"type": "heading", "text": _unescape_text(m.group(1))})
            continue
        # 段内的 align / equation 环境拆成独立公式块
        pos = 0
        for em in re.finditer(r"\\begin\{(align\*?|equation\*?)\}(.*?)\\end\{\1\}", part, re.S):
            before = part[pos:em.start()].strip()
            if before:
                blocks.append({"type": "paragraph", "text": _unescape_text(before)})
            n += 1
            blocks.append({"type": "equation", "key": f"eq:{prefix}-{n}", "latex": em.group(2).strip()})
            pos = em.end()
        rest = part[pos:].strip()
        if rest:
            blocks.append({"type": "paragraph", "text": _unescape_text(rest)})
    return blocks


BUILTIN_EQ = {
    "shewhart": [r"S_t = |x_t|, \quad \text{alarm if } S_t > h"],
    "ewma": [r"z_t = \lambda x_t + (1-\lambda) z_{t-1}, \quad z_0 = 0",
             r"S_t = \frac{|z_t|}{\sqrt{\lambda/(2-\lambda)}}, \quad \text{alarm if } S_t > h"],
    "cusum": [r"C_t^{+} = \max\{0, C_{t-1}^{+} + x_t - k\}, \quad C_t^{-} = \max\{0, C_{t-1}^{-} - x_t - k\}",
              r"\text{alarm if } \max(C_t^{+}, C_t^{-}) > h"],
    "hotelling_t2": [r"T_t^2 = (\mathbf{x}_t - \boldsymbol{\mu}_0)^\top \boldsymbol{\Sigma}_0^{-1} (\mathbf{x}_t - \boldsymbol{\mu}_0)"],
    "mewma": [r"\mathbf{z}_t = \lambda \mathbf{x}_t + (1-\lambda)\mathbf{z}_{t-1}",
              r"S_t = \frac{2-\lambda}{\lambda}\, \mathbf{z}_t^\top \boldsymbol{\Sigma}_0^{-1} \mathbf{z}_t"],
}


def autofill_method(mid: Any = None, chart: Any = None, calibration: Any = None, lang: str = "zh") -> Dict[str, Any]:
    zh = lang != "en"
    if mid:
        from . import method_api
        m = method_api._get(mid)
        if calibration is not None and not isinstance(calibration, dict):
            raise bad_request("校准结果")
        t = method_api.methods_text(m, calibration)
        prefix = re.sub(r"[^A-Za-z0-9]", "", str(mid))[-8:] or "m"
        blocks = _latex_to_blocks(t["zh" if zh else "en"], prefix)
        seed = (calibration or {}).get("seed") if isinstance(calibration, dict) else None
        prov = _new_prov("method", ("方法论：" if zh else "Method: ") + str(m.get("name") or mid),
                         seed if isinstance(seed, int) and not isinstance(seed, bool) else None,
                         {"definition": {k: m.get(k) for k in ("kind", "text", "params", "direction", "family", "init")},
                          "calibration": calibration}, detail={"id": mid, "calibration": calibration or {}})
        for b in blocks:
            b["prov"] = prov["id"]
        return {"chapter": "method", "blocks": blocks, "provenance": prov}
    if chart:
        from . import api
        ms = {x.get("key"): x for x in api.methods()["methods"]}
        info = ms.get(chart)
        if not info:
            raise InputError("控制图库里没有这个方法")
        params = info.get("params") or []
        ptxt = "；".join(f"{p.get('label') or p.get('name')} = {p.get('default')}" for p in params if isinstance(p, dict)) if params else ""
        if zh:
            txt = (f"基准方法 {info.get('title', chart)}（适合检测{info.get('detects', '—')}）。{info.get('note', '')}"
                   + (f"默认参数：{ptxt}。" if ptxt else "") + (f"参考文献：{info.get('reference')}。" if info.get("reference") else ""))
        else:
            txt = (f"Benchmark method {info.get('title', chart)} (suited to {info.get('detects', '—')}). {info.get('note', '')}"
                   + (f" Default parameters: {ptxt}." if ptxt else "") + (f" Reference: {info.get('reference')}." if info.get("reference") else ""))
        blocks: List[Dict[str, Any]] = [{"type": "heading", "text": str(info.get("title", chart))},
                                        {"type": "paragraph", "text": txt}]
        for i, eq in enumerate(BUILTIN_EQ.get(chart, []), 1):
            blocks.append({"type": "equation", "key": f"eq:{re.sub(r'[^A-Za-z0-9]', '', chart)[:20]}-{i}", "latex": eq})
        return {"chapter": "method", "blocks": blocks, "provenance": None}
    raise InputError("请选择一个保存过的自定义统计量（id）或一个内置控制图（chart）")


def autofill_health(result: Any = None, req: Any = None, lang: str = "zh", ran_at: str = "") -> Dict[str, Any]:
    """从“数据体检”的结果（或直接给数据集重新体检）生成实证分析章节的块。"""
    zh = lang != "en"
    if not isinstance(result, dict) or not isinstance(result.get("checks"), list):
        if isinstance(req, dict) and req.get("dataset"):
            from . import health_api
            result = health_api.check(req)
        else:
            raise InputError("还没有“数据体检”的结果：请先在那一页对数据集做一次体检")
    inp = result.get("input") if isinstance(result.get("input"), dict) else {}
    name = str(inp.get("name") or inp.get("dataset") or "")
    cfg = {"input": inp, "meta": result.get("meta")}
    prov = _new_prov("health", ("数据体检：" if zh else "Data check: ") + name, None, cfg, ran_at,
                     {"dataset": inp.get("dataset"), "columns": inp.get("columns")})
    ptxt = _prov_text(prov, lang)
    tkey = f"tab:health-{prov['config_hash'][:6]}"
    metrics = result.get("metrics") if isinstance(result.get("metrics"), dict) else {}
    nrow, dim = metrics.get("n_rows"), metrics.get("dim")
    cols = inp.get("columns") or metrics.get("columns") or []
    lab = {"ok": "通过" if zh else "OK", "warn": "注意" if zh else "Warning", "bad": "不满足" if zh else "Problem",
           "info": "提示" if zh else "Info"}
    rows = []
    for c in result["checks"][:60]:
        if not isinstance(c, dict):
            continue
        nm = c.get("name")
        nm = nm.get(lang) or nm.get("zh") if isinstance(nm, dict) else (nm or c.get("key", ""))
        val = c.get("value")
        val = val.get(lang) or val.get("zh") if isinstance(val, dict) else (val or "")
        rows.append([str(nm or ""), lab.get(c.get("status"), str(c.get("status") or "")), str(val or "")[:280]])
    if zh:
        intro = (f"实证数据为“{name}”" + (f"，共 {nrow} 行、{dim} 个数值列" if nrow is not None else "")
                 + (f"（{'、'.join(str(x) for x in cols[:12])}）" if cols else "")
                 + f"。建模前先做了数据体检，逐项结果见[[{tkey}]]。" + ptxt)
    else:
        intro = (f"The empirical data set is “{name}”" + (f" with {nrow} rows and {dim} numeric columns" if nrow is not None else "")
                 + (f" ({', '.join(str(x) for x in cols[:12])})" if cols else "")
                 + f". A data check was run before modelling; item-by-item results are in [[{tkey}]]." + ptxt)
    blocks: List[Dict[str, Any]] = [
        {"type": "heading", "text": "数据描述与体检" if zh else "Data description and checks"},
        {"type": "paragraph", "text": intro, "prov": prov["id"]},
        {"type": "table", "key": tkey, "caption": "数据体检结果" if zh else "Data check results",
         "headers": ["检查项", "结论", "结果"] if zh else ["Check", "Status", "Result"], "rows": rows, "prov": prov["id"]},
    ]
    head, finds, cauts = _interp_lines(result.get("interpretation"), lang)
    if head or finds:
        blocks.append({"type": "paragraph", "text": " ".join([x for x in [head] + finds if x]), "prov": prov["id"]})
    adv = result.get("advice") if isinstance(result.get("advice"), dict) else {}
    rules = [r for r in (adv.get("rules") or []) if isinstance(r, dict)]
    if rules:
        items = []
        for r in rules[:8]:
            t = r.get(lang) if isinstance(r.get(lang), dict) else (r.get("zh") if isinstance(r.get("zh"), dict) else {})
            if t.get("title"):
                items.append(str(t["title"]).rstrip("。."))
        if items:
            blocks.append({"type": "paragraph", "prov": prov["id"],
                           "text": ("据此采取的处理：" + "；".join(items) + "。") if zh else ("Resulting choices: " + "; ".join(items) + ".")})
    plan = adv.get("plan") if isinstance(adv.get("plan"), dict) else None
    if plan and plan.get("phase1"):
        p1, p2 = plan.get("phase1"), plan.get("phase2")
        if zh:
            t = f"第一阶段（Phase I）取第 {p1[0]}–{p1[1]} 行估计参数和控制限" + (f"，第 {p2[0]}–{p2[1]} 行作为第二阶段监控" if p2 else "") + \
                (f"；目标 ARL₀ = {plan.get('target_arl0')}" if plan.get("target_arl0") else "") + \
                (f"；对比方法：{', '.join(map(str, plan.get('benchmarks') or []))}" if plan.get("benchmarks") else "") + "。"
        else:
            t = f"Phase I uses rows {p1[0]}–{p1[1]} to estimate parameters and limits" + (f", and rows {p2[0]}–{p2[1]} are monitored in Phase II" if p2 else "") + \
                (f"; target ARL₀ = {plan.get('target_arl0')}" if plan.get("target_arl0") else "") + \
                (f"; benchmarks: {', '.join(map(str, plan.get('benchmarks') or []))}" if plan.get("benchmarks") else "") + "."
        blocks.append({"type": "paragraph", "text": t, "prov": prov["id"]})
    if cauts:
        blocks.append({"type": "paragraph", "text": ("需要注意：" if zh else "Cautions: ") + " ".join(cauts), "prov": prov["id"]})
    return {"chapter": "empirical", "blocks": blocks, "provenance": prov}


def autofill_analysis(results: Any, lang: str = "zh", ran_at: str = "") -> Dict[str, Any]:
    """其他分析页的结果（网页从最近结果里挑出来）：[{title, interpretation?, table?: {headers, rows}, config?}]。"""
    if not isinstance(results, list) or not results or len(results) > 20:
        raise InputError("请给出 1–20 个分析结果")
    zh = lang != "en"
    blocks: List[Dict[str, Any]] = []
    provs = []
    for r in results:
        if not isinstance(r, dict):
            continue
        title = _s(r.get("title"), 200, False) or ("分析结果" if zh else "Analysis")
        cfg = r.get("config") if isinstance(r.get("config"), (dict, list)) else {}
        seed = cfg.get("seed") if isinstance(cfg, dict) else None
        prov = _new_prov("analysis", title, seed if isinstance(seed, int) and not isinstance(seed, bool) else None, cfg, ran_at)
        provs.append(prov)
        blocks.append({"type": "heading", "text": title})
        head, finds, cauts = _interp_lines(r.get("interpretation"), lang)
        txt = " ".join(x for x in [head] + finds if x)
        if txt:
            blocks.append({"type": "paragraph", "text": txt + _prov_text(prov, lang), "prov": prov["id"]})
        tb = r.get("table")
        if isinstance(tb, dict) and isinstance(tb.get("rows"), list):
            blocks.append({"type": "table", "key": f"tab:an-{prov['config_hash'][:6]}-{len(blocks)}", "caption": title,
                           "headers": [str(h) for h in (tb.get("headers") or [])][:MAX_COLS],
                           "rows": [[str(c) for c in row][:MAX_COLS] for row in tb["rows"][:MAX_ROWS] if isinstance(row, list)],
                           "prov": prov["id"]})
        if cauts:
            blocks.append({"type": "paragraph", "text": ("需要注意：" if zh else "Cautions: ") + " ".join(cauts), "prov": prov["id"]})
    if not blocks:
        raise InputError("分析结果里没有可写入的内容")
    return {"chapter": "empirical", "blocks": blocks, "provenance": provs[0] if len(provs) == 1 else None,
            "provenances": provs}


def _pct(v: Any) -> str:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return "--"
    return "--" if x != x else f"{x * 100:+.1f}%"


def autofill_repro(compare: Any, plan: Any = None, result: Any = None, meta: Any = None,
                   lang: str = "zh", ran_at: str = "") -> Dict[str, Any]:
    """从“论文复现”最近一次的对照结果生成数值模拟章节的块：说明段落 + “复现结果与原文对比”表。

    compare：repro.compare 的返回（tables[].rows[].cells[]）；plan / result 只用来取随机种子和设置，
    meta：论文题录（title、authors、year、doi、arxiv），可省略。
    表格每行一格：控制图、偏移、原文报告值、复现值（± SE）、差异（绝对差与相对差，超出阈值的标 *）。
    """
    if not isinstance(compare, dict) or not isinstance(compare.get("tables"), list) or not compare["tables"]:
        raise InputError("还没有“论文复现”的对照结果：请先在那一页运行一次复现")
    zh = lang != "en"
    plan = plan if isinstance(plan, dict) else {}
    result = result if isinstance(result, dict) else {}
    meta = meta if isinstance(meta, dict) else {}
    rcfg = result.get("config") if isinstance(result.get("config"), dict) else {}
    seed = rcfg.get("seed", plan.get("seed"))
    seed = int(seed) if isinstance(seed, (int, float)) and not isinstance(seed, bool) else None
    summ = compare.get("summary") if isinstance(compare.get("summary"), dict) else {}
    title = _s(meta.get("title"), 300, False)
    cfg = {"plan": {k: plan.get(k) for k in ("process", "fault", "deltas", "target_arl0", "precision", "n_oc", "seed")
                    if k in plan},
           "paper": {k: meta.get(k) for k in ("title", "year", "doi", "arxiv") if meta.get(k)},
           "tolerance_pct": summ.get("tolerance_pct")}
    label = ("论文复现：" if zh else "Reproduction: ") + (title or ("未命名论文" if zh else "untitled paper"))
    prov = _new_prov("repro", label[:300], seed, cfg, ran_at,
                     {"paper": cfg["paper"], "seeds": {"seed": seed}, "tolerance_pct": summ.get("tolerance_pct"),
                      "cells": summ.get("cells"), "compared": summ.get("compared"), "flagged": summ.get("flagged")})
    ptxt = _prov_text(prov, lang)
    tkey = f"tab:repro-{prov['config_hash'][:6]}"
    headers = (["控制图", "偏移 δ", "原文报告", "复现（± SE）", "差异（相对差）"] if zh
               else ["Chart", "Shift δ", "Reported", "Reproduced (± SE)", "Difference (relative)"])
    rows: List[List[str]] = []
    multi = len(compare["tables"]) > 1
    for t in compare["tables"]:
        if not isinstance(t, dict) or not isinstance(t.get("rows"), list):
            continue
        tid = _s(t.get("id"), 40, False)
        for r in t["rows"]:
            if not isinstance(r, dict) or not isinstance(r.get("cells"), list):
                continue
            for c in r["cells"]:
                if not isinstance(c, dict):
                    continue
                chart = _s(c.get("col"), 120, False)
                if multi and tid:
                    chart = f"{chart}（{tid}）" if zh else f"{chart} ({tid})"
                rep = c.get("reproduced")
                if isinstance(rep, (int, float)) and not isinstance(rep, bool):
                    se = c.get("se_reproduced")
                    rtxt = _fmt(rep) + ("" if c.get("exact") or not isinstance(se, (int, float)) else f" ± {_fmt(se)}")
                    dtxt = (f"{_fmt(c.get('abs_diff'))}（{_pct(c.get('rel_diff'))}）" if zh
                            else f"{_fmt(c.get('abs_diff'))} ({_pct(c.get('rel_diff'))})")
                    if c.get("flag"):
                        dtxt += " *"
                else:
                    rtxt = ("未运行" if zh else "not run") if c.get("status") == "not_run" else "--"
                    dtxt = "--"
                rows.append([chart, _fmt(r.get("delta"), 2), _fmt(c.get("reported")), rtxt, dtxt])
                if len(rows) >= MAX_ROWS:
                    break
            if len(rows) >= MAX_ROWS:
                break
    if not rows:
        raise InputError("复现对照结果里没有可写入的格子")
    tol = summ.get("tolerance_pct")
    agree = summ.get("agree_pct")
    paper_ref = f"“{title}”" if title else ("原文" if zh else "the original paper")
    if zh:
        para = (f"为检验控制台实现的可靠性，按{paper_ref}的模拟设置重新计算了其报告的 ARL，逐格对照见[[{tkey}]]。"
                f"共对照 {summ.get('compared', '--')} 个格子（总 {summ.get('cells', '--')} 格），"
                f"{agree if agree is not None else '--'}% 与原文一致，{summ.get('flagged', '--')} 格超出阈值"
                f"（阈值取 max(2·SE, {_fmt(tol, 1)}% × 原文值, 原文数值的舍入误差)）"
                + (f"，最大相对差 {_fmt((summ.get('max_abs_rel') or 0) * 100, 1)}%" if summ.get("max_abs_rel") is not None else "")
                + f"。随机种子为 {seed if seed is not None else '--'}，同一种子可完全复现。" + ptxt)
    else:
        para = (f"To check the console's implementation, the ARLs reported in {paper_ref} were recomputed under its simulation "
                f"settings; the cell-by-cell comparison is in [[{tkey}]]. Of {summ.get('compared', '--')} compared cells "
                f"({summ.get('cells', '--')} in total), {agree if agree is not None else '--'}% agree with the paper and "
                f"{summ.get('flagged', '--')} exceed the threshold max(2·SE, {_fmt(tol, 1)}% × reported value, rounding of the reported value)"
                + (f"; the largest relative difference is {_fmt((summ.get('max_abs_rel') or 0) * 100, 1)}%" if summ.get("max_abs_rel") is not None else "")
                + f". The random seed is {seed if seed is not None else '--'}; the same seed reproduces the results exactly." + ptxt)
    blocks: List[Dict[str, Any]] = [
        {"type": "heading", "text": "复现结果与原文对比" if zh else "Reproduced results versus the original paper"},
        {"type": "paragraph", "text": para, "prov": prov["id"]},
        {"type": "table", "key": tkey, "caption": "复现结果与原文对比" if zh else "Reproduced results versus the original paper",
         "headers": headers, "rows": rows, "prov": prov["id"],
         "note": ("差异 = 复现 − 原文；标 * 的格子超出阈值。马尔可夫链算出的值没有 ± SE。" if zh
                  else "Difference = reproduced − reported; * marks cells beyond the threshold. Markov-chain values have no ± SE.")},
    ]
    assumptions = [a for a in (compare.get("assumptions") or plan.get("assumptions") or []) if isinstance(a, dict)]
    if assumptions:
        items = [_s(a.get(lang) or a.get("zh") or a.get("text") or "", 200, False) for a in assumptions[:10]]
        items = [x.rstrip("。.") for x in items if x]
        if items:
            blocks.append({"type": "paragraph", "prov": prov["id"],
                           "text": ("原文没有写明、复现时补充的假设：" + "；".join(items) + "。") if zh
                           else ("Assumptions added where the paper was silent: " + "; ".join(items) + ".")})
    return {"chapter": "simulation", "blocks": blocks, "provenance": prov}


# ====================================================================== 文献（来自研究笔记本）
def card_map() -> Dict[str, Dict[str, Any]]:
    return {p["cite_key"]: p for p in notebook.paper_cards()}


_BIB_ESC = {"&": r"\&", "%": r"\%", "#": r"\#", "_": r"\_", "$": r"\$", "~": r"\textasciitilde{}",
            "^": r"\textasciicircum{}", "\\": r"\textbackslash{}"}


def bib_entry(card: Dict[str, Any], key: str) -> str:
    """一张文献卡片 → BibTeX 条目。题目、期刊里的 & % # _ 等转义（否则 LaTeX 编译出错）；
    题目外加一层花括号，保住 EWMA、CUSUM 这类大写（plainnat 等样式默认会把题目改成小写）。
    doi / url 原样（hyperref 的 \\url 能处理）。"""
    def esc(v: Any) -> str:
        s = re.sub(r"[{}]", "", str(v)).replace("\n", " ").strip()
        return "".join(_BIB_ESC.get(ch, ch) for ch in s)

    raw = lambda v: re.sub(r"[{}\s]", "", str(v))
    author = (card.get("author") or "").replace("; ", " and ").replace(";", " and ")
    fields = [("title", "{" + esc(card["title"]) + "}" if card.get("title") else None), ("author", esc(author) if author else None),
              ("year", esc(card.get("year")) if card.get("year") not in (None, "") else None),
              ("journal", esc(card.get("venue")) if card.get("venue") else None),
              ("doi", raw(card.get("doi")) if card.get("doi") else None), ("url", raw(card.get("url")) if card.get("url") else None)]
    return f"@article{{{key},\n" + ",\n".join(f"  {k} = {{{v}}}" for k, v in fields if v) + "\n}\n"


def bib_for(keys: List[str], cards: Dict[str, Dict[str, Any]]) -> str:
    return "\n".join(bib_entry(cards[k], k) for k in keys if k in cards)


# ====================================================================== 共用：拆公式、转义、括号检查
_TEX = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{",
        "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}", "<": r"\textless{}", ">": r"\textgreater{}",
        "|": r"\textbar{}"}


def split_math(s: str) -> List[Tuple[bool, str]]:
    """把文字按 $…$ / $$…$$ 拆开：[(是否公式, 片段)]。\\$ 当作普通美元符号。"""
    out: List[Tuple[bool, str]] = []
    i, n, buf = 0, len(s), []
    while i < n:
        if s[i] == "\\" and i + 1 < n and s[i + 1] == "$":
            buf.append("\\$")
            i += 2
            continue
        if s[i] == "$":
            dbl = s.startswith("$$", i)
            close = s.find("$$" if dbl else "$", i + (2 if dbl else 1))
            while close > 0 and s[close - 1] == "\\":
                close = s.find("$$" if dbl else "$", close + 1)
            if close > i:
                if buf:
                    out.append((False, "".join(buf)))
                    buf = []
                end = close + (2 if dbl else 1)
                out.append((True, s[i:end]))
                i = end
                continue
        buf.append(s[i])
        i += 1
    if buf:
        out.append((False, "".join(buf)))
    return out


_UNI_CMD = {"α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "δ": r"\delta", "ε": r"\varepsilon", "ζ": r"\zeta",
            "η": r"\eta", "θ": r"\theta", "κ": r"\kappa", "λ": r"\lambda", "μ": r"\mu", "ν": r"\nu", "ξ": r"\xi",
            "π": r"\pi", "ρ": r"\rho", "σ": r"\sigma", "τ": r"\tau", "φ": r"\varphi", "χ": r"\chi", "ψ": r"\psi",
            "ω": r"\omega", "Γ": r"\Gamma", "Δ": r"\Delta", "Θ": r"\Theta", "Λ": r"\Lambda", "Σ": r"\Sigma",
            "Φ": r"\Phi", "Ψ": r"\Psi", "Ω": r"\Omega", "±": r"\pm", "≈": r"\approx", "≤": r"\leq", "≥": r"\geq",
            "≠": r"\neq", "×": r"\times", "→": r"\rightarrow", "∞": r"\infty", "−": "-", "√": r"\surd", "·": r"\cdot",
            "⋅": r"\cdot", "∑": r"\sum", "∏": r"\prod", "∫": r"\int", "∈": r"\in", "∂": r"\partial", "∼": r"\sim"}
_UNI_MATH = {k: "$" + v + "$" for k, v in _UNI_CMD.items() if v != "-"}
_UNI_MATH.update({"−": "$-$", "₀": "$_0$", "₁": "$_1$", "₂": "$_2$", "²": "$^2$", "⁺": "$^+$", "⁻": "$^-$"})


def tex_escape(s: str) -> str:
    """普通文字 → LaTeX：转义特殊字符，常见的希腊字母和数学符号换成公式写法（pdflatex 也能编译）。"""
    s = s.replace("\\$", "\x01")
    s = "".join(_TEX.get(ch, ch) for ch in s)
    s = "".join(_UNI_MATH.get(ch, ch) for ch in s)
    return s.replace("\x01", r"\$")


def math_unicode(s: str) -> str:
    """公式里直接写的希腊字母等 → LaTeX 命令（pdflatex 不认公式里的 Unicode；XeLaTeX 下会用中文字体显示，也不好看）。"""
    return "".join((_UNI_CMD[ch] + " ") if ch in _UNI_CMD else ch for ch in s)


_ENV_RE = re.compile(r"\\(begin|end)\s*\{([^{}]*)\}")


def tex_balanced(s: str) -> bool:
    """花括号（不算 \\{ \\}）配对、\\begin/\\end 成对且次序对。只是结构检查，不保证能编译。"""
    depth, i = 0, 0
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 2
            continue
        if c == "%":
            j = s.find("\n", i)
            i = len(s) if j < 0 else j
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth < 0:
                return False
        i += 1
    if depth:
        return False
    stack: List[str] = []
    for kind, name in _ENV_RE.findall(s):
        if kind == "begin":
            stack.append(name)
        elif not stack or stack.pop() != name:
            return False
    return not stack


def _multiline(body: str) -> bool:
    """顶层（不在花括号或环境里）有没有 \\\\ 或 &。"""
    depth, env, i = 0, 0, 0
    while i < len(body):
        if body.startswith("\\begin", i):
            env += 1
            i += 6
            continue
        if body.startswith("\\end", i):
            env -= 1
            i += 4
            continue
        c = body[i]
        if c == "\\":
            if body.startswith("\\\\", i) and depth == 0 and env == 0:
                return True
            i += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif c == "&" and depth == 0 and env == 0:
            return True
        i += 1
    return False


# 公式会原样写进 main.tex：能读写本机文件、运行命令（配合 -shell-escape）、改字符类别或定义新命令的写法不许出现。
# 项目文件可能是别人给的，编译时这些写法可以执行命令，或把本机文件内容排进 PDF。
_TEX_DANGER = re.compile(
    r"\\(?:write\d*|immediate|input|include|includeonly|openin|openout|read|readline|closein|closeout|endinput|"
    r"catcode|lccode|uccode|mathcode|delcode|sfcode|csname|endcsname|def|edef|gdef|xdef|let|futurelet|"
    r"newcommand|renewcommand|providecommand|DeclareRobustCommand|DeclareMathOperator|newenvironment|renewenvironment|"
    r"usepackage|RequirePackage|documentclass|special|directlua|latelua|luaexec|luadirect|luacode|ShellEscape|"
    r"newread|newwrite|scantokens|everyjob|everypar|everymath|everydisplay|everyhbox|everyvbox|everycr|everyeof|"
    r"output|jobname|primitive|pdfprimitive|expandafter|makeatletter|loop|pdffiledump|pdfmdfivesum|pdffilesize|"
    r"pdffilemoddate|filemodtime|includegraphics|includesvg|verbatiminput|lstinputlisting|IfFileExists|InputIfFileExists|"
    r"pdfobj|pdfximage|pdfliteral|pdfstartlink|message|typeout|errmessage|batchmode|nonstopmode|scrollmode|"
    r"input@path|font|openany|href|url|tracingall)(?![A-Za-z@])|\^\^")


def tex_unsafe(s: str) -> Optional[str]:
    """公式里不允许的写法（返回第一个，例如 \\write18）；没有时返回 None。"""
    m = _TEX_DANGER.search(s or "")
    return m.group(0) if m else None


def _eq_body(latex: str) -> str:
    s = (latex or "").strip()
    for a, b in (("$$", "$$"), ("\\[", "\\]"), ("$", "$")):
        if s.startswith(a) and s.endswith(b) and len(s) >= len(a) + len(b):
            s = s[len(a):len(s) - len(b)].strip()
            break
    m = re.fullmatch(r"\\begin\{(equation\*?|align\*?|gather\*?)\}(.*)\\end\{\1\}", s, re.S)
    if m:
        s = m.group(2).strip()
    return math_unicode(s)


_CJK = re.compile(r"[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]")


def _needs_cjk(paper: Dict[str, Any]) -> bool:
    if paper.get("lang", "zh") == "zh":
        return True
    texts = [paper.get("title") or "", paper.get("author") or ""]
    for ch in paper["chapters"]:
        texts.append(ch.get("title") or "")
        for b in ch["blocks"]:
            texts += _texts(b) + [b.get("latex") or ""] + [str(c) for c in b.get("headers") or []]
            texts += [str(c) for r in b.get("rows") or [] for c in r]
    return any(_CJK.search(t) for t in texts)


def _one_line(s: str) -> str:
    return re.sub(r"\s*\n\s*", " ", s or "").strip()


# ====================================================================== LaTeX
def _latex_inline(text: str, labels: Dict[str, Any], lang: str, cites_ok: set, warn: List[str]) -> str:
    """正文 → LaTeX：公式原样（括号不配对时当文字转义并提示），其余转义；[[fig:k]] → 图~\\ref{fig:k}；
    [@k] → \\citep{k}；**粗体** → \\textbf。"""
    holders: List[str] = []

    def hold(v: str) -> str:
        holders.append(v)
        return f"\x00{len(holders) - 1}\x00"

    for a, b, keys in reversed(parse_cites(text)):
        good = [k for k in keys if k in cites_ok]
        for k in keys:
            if k not in cites_ok:
                warn.append(f"引用键 {k} 不在研究笔记本的文献卡片里，没有写进正文")
        text = text[:a].rstrip(" \t") + (hold("~\\citep{" + ",".join(good) + "}") if good else "") + text[b:]

    def ref(m):
        k = f"{m.group(1)}:{m.group(2)}"
        w = PREFIX[lang][m.group(1)]
        if k not in labels:
            return hold(f"{w}~??")
        if m.group(1) == "eq":
            return hold(("式~" if lang == "zh" else "Eq.~") + "\\eqref{" + k + "}")
        return hold(f"{w}~\\ref{{{k}}}")

    text = _REF_TOKEN.sub(ref, text)
    out = []
    for is_math, seg in split_math(text):
        bad = tex_unsafe(seg) if is_math else None
        if is_math and not bad and tex_balanced(seg) and "\x00" not in seg:
            out.append(math_unicode(seg))
        else:
            if bad:
                warn.append(f"行内公式里有不允许的命令 {bad}（可能读写文件或运行命令），已按普通文字导出")
            elif is_math:
                warn.append(f"行内公式 {seg[:60]} 括号不配对，按普通文字导出")
            e = tex_escape(seg)
            e = re.sub(r"\*\*(.+?)\*\*", r"\\textbf{\1}", e)
            out.append(e)
    res = "".join(out)
    return re.sub(r"\x00(\d+)\x00", lambda m: holders[int(m.group(1))], res)


def _latex_cell(s: str, labels, lang, cites_ok, warn) -> str:
    return _latex_inline(_one_line(str(s)), labels, lang, cites_ok, warn)


def _fig_name(key: str) -> str:
    return re.sub(r"[^A-Za-z0-9-]", "-", key)


def to_latex(paper: Dict[str, Any], cards: Dict[str, Dict[str, Any]], rasters: Dict[str, str]) -> Tuple[str, List[str], List[str]]:
    """返回 (main.tex 文字, 正文引用到且存在的键, 提示)。

    rasters：{图键: 'png'|'pdf'}，表示 figures/ 下有这张图的位图版本（用 \\includegraphics）；
    其余只有 SVG 的图：figures/ 里有同名 PDF 时自动用它，否则留占位框（不用 svg 宏包，编译不需要 -shell-escape）。
    模板：article + amsmath/amssymb + graphicx + booktabs + natbib（数字编号）+ hyperref；有中文时加 ctex，须用 XeLaTeX。"""
    lang = paper.get("lang", "zh")
    zh = lang == "zh"
    cjk = _needs_cjk(paper)
    num = numbering(paper)
    labels = num["labels"]
    warn: List[str] = [f"交叉引用 [[{k}]] 找不到对应的图、表或公式" for k in num["missing_refs"]]
    cites_ok = set(cards)
    used: List[str] = []
    for k in num["cited"]:
        if k in cites_ok and k not in used:
            used.append(k)
    provs = {p["id"]: p for p in paper.get("provenance") or []}
    need_svg = any(b["type"] == "figure" and b.get("svg") and b["key"] not in rasters
                   for ch in paper["chapters"] for b in ch["blocks"])
    L = (["% !TEX program = xelatex"] if cjk else ["% !TEX program = pdflatex"]) + [
        f"% 由 SPC 科研控制台生成（{_now()}）。说明见 README.md。",
        ("% 编译：含中文，须用 XeLaTeX。Overleaf 上传压缩包即可（附带的 latexmkrc 已指定 XeLaTeX；"
         "如未生效：Menu → Compiler → XeLaTeX）。本地：latexmk -xelatex main.tex") if cjk else
        "% 编译：Overleaf 上传压缩包即可。本地：latexmk -pdf main.tex（或 pdflatex → bibtex → pdflatex ×2）",
        "% 改投 Elsevier 期刊：第一行换成 \\documentclass[preprint,12pt]{elsarticle}，删去 natbib 一行（elsarticle 自带），"
        "题目、作者、摘要改写进 frontmatter 环境。",
        r"\documentclass[11pt,a4paper]{article}"]
    if cjk:
        L.append(r"\usepackage[UTF8]{ctex}            % 中文（xeCJK）：须 XeLaTeX 或 LuaLaTeX 编译")
    else:
        L.append(r"\usepackage[T1]{fontenc}")
    L += [r"\usepackage[margin=2.5cm]{geometry}", r"\usepackage{amsmath,amssymb}", r"\usepackage{graphicx}",
          r"\usepackage{booktabs}"]
    if need_svg:   # 不用 svg 宏包：它要 -shell-escape（允许编译时运行命令），别人给的文件不安全
        L.append("% 有的图只有 SVG：请把 figures/ 里的 .svg 转成同名 .pdf（例如 inkscape 图.svg --export-filename=图.pdf），"
                 "重新编译即自动换上。")
    L += [r"\usepackage[numbers,sort&compress]{natbib}" + ("  % 中文期刊可改用 gbt7714 宏包（国标 GB/T 7714 格式）" if zh else ""),
          r"\usepackage[hidelinks]{hyperref}          % 放在最后",
          "",
          r"\title{" + tex_escape(_one_line(paper.get("title") or "")) + "}",
          r"\author{" + tex_escape(_one_line(paper.get("author") or "")) + "}", r"\date{\today}", "",
          r"\begin{document}", r"\maketitle", ""]
    for ch in paper["chapters"]:
        key = ch["key"]
        if key == "references":
            continue
        blocks = ch["blocks"]
        if key == "abstract":
            if blocks:
                L.append(r"\begin{abstract}")
                L += _latex_blocks(blocks, labels, lang, cites_ok, warn, provs, rasters, in_abstract=True)
                L += [r"\end{abstract}", ""]
            continue
        L.append(r"\section{" + tex_escape(_one_line(ch["title"])) + "}")
        L.append(r"\label{sec:" + key + "}")
        L += _latex_blocks(blocks, labels, lang, cites_ok, warn, provs, rasters)
        L.append("")
    if used:
        L += [r"\bibliographystyle{plainnat}", r"\bibliography{refs}", ""]
    used_prov = [p for p in paper.get("provenance") or []
                 if any(b.get("prov") == p["id"] for ch in paper["chapters"] for b in ch["blocks"])]
    if used_prov:
        L += [r"\appendix", r"\section{" + ("可复现信息" if zh else "Reproducibility information") + "}",
              r"\begin{itemize}"]
        for p in used_prov:
            L.append(r"\item " + tex_escape(_one_line(_prov_text(p, lang).strip(" （）()").replace("出处：", "").replace("Source: ", ""))))
        L += [r"\end{itemize}", ""]
    L += [r"\end{document}", ""]
    return "\n".join(L), used, list(dict.fromkeys(warn))


def _latex_blocks(blocks, labels, lang, cites_ok, warn, provs, rasters, in_abstract=False) -> List[str]:
    L: List[str] = []
    for b in blocks:
        t = b["type"]
        prov = provs.get(b.get("prov"))
        if prov:
            L.append("% " + _one_line(_prov_text(prov, "zh").strip("（）")))
        if t == "heading":
            L.append((r"\paragraph{" if in_abstract else r"\subsection{") + tex_escape(_one_line(b["text"])) + "}")
        elif t == "paragraph":
            if b["text"].strip():
                L += [_latex_inline(b["text"], labels, lang, cites_ok, warn), ""]
        elif t == "citation":
            good = [k for k in b.get("keys") or [] if k in cites_ok]
            for k in b.get("keys") or []:
                if k not in cites_ok:
                    warn.append(f"引用键 {k} 不在研究笔记本的文献卡片里，没有写进正文")
            if good:
                L += [r"\citep{" + ",".join(good) + "}", ""]
        elif t == "equation":
            body = _eq_body(b.get("latex") or "")
            if not body:
                continue
            bad = tex_unsafe(body)
            if bad:   # 不写进 main.tex（连注释也不写），只留占位
                warn.append(f"公式 {b['key']} 里有不允许的命令 {bad}（可能读写本机文件或运行命令），没有写进 main.tex，"
                            "请在论文页改掉后再导出")
                L += ["% 这个公式里有不允许的命令（可能读写本机文件或运行命令），没有写进来：", r"\begin{equation}",
                      r"\text{??}", r"\label{" + b["key"] + "}", r"\end{equation}", ""]
                continue
            if not tex_balanced(body):
                warn.append(f"公式 {b['key']} 的括号或环境不配对，已注释掉，请在 main.tex 里改好")
                L += ["% 下面这个公式括号或环境不配对，已注释掉：", *("% " + x for x in body.splitlines()),
                      r"\begin{equation}", r"\text{??}", r"\label{" + b["key"] + "}", r"\end{equation}", ""]
                continue
            if _multiline(body):
                L += [r"\begin{equation}", r"\begin{aligned}", body, r"\end{aligned}", r"\label{" + b["key"] + "}",
                      r"\end{equation}", ""]
            else:
                L += [r"\begin{equation}", body, r"\label{" + b["key"] + "}", r"\end{equation}", ""]
        elif t == "figure":
            if in_abstract:
                continue
            name = "figures/" + _fig_name(b["key"])
            L += [r"\begin{figure}[htbp]", r"\centering"]
            if not b.get("svg"):
                L.append(r"\fbox{\parbox{0.8\linewidth}{\centering " + ("（此处放图）" if lang == "zh" else "(figure)") + "}}")
            elif b["key"] in rasters:
                L.append(r"\includegraphics[width=0.9\linewidth]{" + name + "." + rasters[b["key"]] + "}")
                L.append(f"% 矢量原图：{name}.svg")
            else:
                # 只有 SVG：不用 svg 宏包（它要 -shell-escape 调用 Inkscape）。把 SVG 转成同名 PDF 后自动换上
                ph = "（此处放图：先把 " + name + ".svg 转成 " + name + ".pdf）" if lang == "zh" else \
                    "(figure: convert " + name + ".svg to " + name + ".pdf first)"
                L.append(r"\IfFileExists{" + name + r".pdf}{\includegraphics[width=0.9\linewidth]{" + name + r".pdf}}"
                         r"{\fbox{\parbox{0.8\linewidth}{\centering\footnotesize " + tex_escape(ph) + "}}}")
            L += [r"\caption{" + _latex_inline(_one_line(b.get("caption") or ""), labels, lang, cites_ok, warn) + "}",
                  r"\label{" + b["key"] + "}", r"\end{figure}", ""]
        elif t == "table":
            if in_abstract:
                continue
            heads, rows = b.get("headers") or [], b.get("rows") or []
            ncol = max([len(heads)] + [len(r) for r in rows] + [1])
            L += [r"\begin{table}[htbp]", r"\centering",
                  r"\caption{" + _latex_inline(_one_line(b.get("caption") or ""), labels, lang, cites_ok, warn) + "}",
                  r"\label{" + b["key"] + "}", r"\begin{tabular}{l" + "c" * (ncol - 1) + "}", r"\toprule"]
            pad = lambda r: list(r) + [""] * (ncol - len(r))
            if heads:
                L += [" & ".join(_latex_cell(h, labels, lang, cites_ok, warn) for h in pad(heads)) + r" \\", r"\midrule"]
            for r in rows:
                L.append(" & ".join(_latex_cell(c, labels, lang, cites_ok, warn) for c in pad(r)) + r" \\")
            L.append(r"\bottomrule")
            L.append(r"\end{tabular}")
            if b.get("note"):
                L.append(r"\par\smallskip{\footnotesize " + _latex_inline(_one_line(b["note"]), labels, lang, cites_ok, warn) + "}")
            L += [r"\end{table}", ""]
    return L


LATEXMKRC = ("# 用 XeLaTeX 编译（文中有中文）。Overleaf 和本地 latexmk 都会读这个文件。\n"
             "$pdf_mode = 5;\n$postscript_mode = $dvi_mode = 0;\n")


def _latex_readme(lang: str, cjk: bool, n_png: int, n_pdf: int, n_svg_only: int, cited: int) -> str:
    if lang == "en":
        lines = ["# LaTeX project (exported from SPC Lab console)", "",
                 "## Open in Overleaf", "",
                 "1. Overleaf → New Project → Upload Project → choose this zip file.",
                 "2. Open `main.tex` and press Recompile."]
        if cjk:
            lines.append("3. The text contains Chinese, so it must be compiled with XeLaTeX. The included `latexmkrc` selects "
                         "XeLaTeX automatically; if not, choose Menu → Compiler → XeLaTeX.")
        lines += ["", "## Compile locally", "",
                  "    latexmk -xelatex main.tex" if cjk else "    latexmk -pdf main.tex", "",
                  "or run the engine, `bibtex main`, then the engine twice.", "",
                  "## Files", "",
                  "- `main.tex`: the paper (article class; amsmath, graphicx, booktabs, natbib, hyperref"
                  + (", ctex for Chinese" if cjk else "") + ").",
                  f"- `refs.bib`: only the {cited} references actually cited in the text (from the research notebook's paper cards).",
                  f"- `figures/`: every figure as SVG (vector, editable); {n_png} also as PNG and {n_pdf} as PDF, used by `\\includegraphics`."]
        if n_svg_only:
            lines.append(f"- {n_svg_only} figure(s) only have SVG. Convert each `figures/*.svg` to a PDF with the same name "
                         "(e.g. in Inkscape: File → Save As → PDF, or `inkscape fig.svg --export-filename=fig.pdf`) and "
                         "recompile; until then a placeholder box is shown. Do not compile with `-shell-escape`: "
                         "the project never needs it, and it lets a document run commands on your computer.")
        lines += ["", "## Tips", "",
                  "- To submit to an Elsevier journal, switch the class to `elsarticle` (see the comment at the top of main.tex).",
                  "- Every number filled in automatically carries its source (run, random seed, configuration hash) "
                  "in a comment and in the appendix."]
    else:
        lines = ["# LaTeX 项目（SPC 科研控制台导出）", "",
                 "## 在 Overleaf 打开", "",
                 "1. Overleaf → New Project → Upload Project → 选这个 zip 文件。",
                 "2. 打开 `main.tex`，点 Recompile。"]
        if cjk:
            lines.append("3. 文中有中文，必须用 XeLaTeX 编译。压缩包里的 `latexmkrc` 已经指定 XeLaTeX；"
                         "如果没生效，在 Menu → Compiler 里选 XeLaTeX。")
        lines += ["", "## 在本机编译", "",
                  "    latexmk -xelatex main.tex" if cjk else "    latexmk -pdf main.tex", "",
                  "或者依次运行：" + ("xelatex main → bibtex main → xelatex main → xelatex main" if cjk
                                     else "pdflatex main → bibtex main → pdflatex main → pdflatex main"), "",
                  "## 文件", "",
                  "- `main.tex`：正文（article 文档类；amsmath、graphicx、booktabs、natbib、hyperref"
                  + ("，中文用 ctex" if cjk else "") + "）。",
                  f"- `refs.bib`：只含正文里真正引用到的 {cited} 篇文献（来自研究笔记本的文献卡片）。",
                  f"- `figures/`：每张图都有 SVG（矢量，可编辑）；其中 {n_png} 张另有 PNG、{n_pdf} 张另有 PDF，正文用 `\\includegraphics` 插入。"]
        if n_svg_only:
            lines.append(f"- 有 {n_svg_only} 张图只有 SVG：把 `figures/` 里的 .svg 转成同名 .pdf（例如用 Inkscape 打开后“另存为 PDF”，"
                         "或 `inkscape 图.svg --export-filename=图.pdf`），重新编译就会自动换上；转换前正文里是占位框。"
                         "不要加 `-shell-escape` 编译：这个项目用不到它，而它会允许文档在你的电脑上运行命令。")
        lines += ["", "## 提示", "",
                  "- 投 Elsevier 期刊可换成 `elsarticle` 文档类（见 main.tex 开头的注释）；中文期刊的参考文献格式可改用 gbt7714 宏包。",
                  "- 自动填入的数字都在注释和附录“可复现信息”里注明出处（哪次运行、随机种子、配置指纹）。"]
    return "\n".join(lines) + "\n"


# ====================================================================== Markdown（Pandoc 风格）
def _plain_inline(text: str, labels: Dict[str, Any], lang: str, cite_num: Dict[str, int], cites_ok: set,
                  warn: List[str], md: bool = True) -> str:
    """交叉引用换成“图 2”，文献换成 [1, 2]（Word、预览用）。"""
    def ref(m):
        k = f"{m.group(1)}:{m.group(2)}"
        info = labels.get(k)
        return _ref_word(m.group(1), info["number"] if info else None, lang)

    for a, b, keys in reversed(parse_cites(text)):
        good = []
        for k in keys:
            if k in cites_ok:
                cite_num.setdefault(k, len(cite_num) + 1)
                good.append(str(cite_num[k]))
            else:
                warn.append(f"引用键 {k} 不在研究笔记本的文献卡片里，没有写进正文")
        text = text[:a] + (f"[{', '.join(good)}]" if good else "") + text[b:]
    text = _REF_TOKEN.sub(ref, text)
    if not md:
        text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    return text


def _pandoc_inline(text: str, labels: Dict[str, Any], lang: str, cites_ok: set, warn: List[str]) -> str:
    """交叉引用换成“图 2”；文献保留 Pandoc 写法 [@a; @b]（只留文献卡片里有的键）。"""
    def ref(m):
        k = f"{m.group(1)}:{m.group(2)}"
        info = labels.get(k)
        return _ref_word(m.group(1), info["number"] if info else None, lang)

    for a, b, keys in reversed(parse_cites(text)):
        good = [k for k in keys if k in cites_ok]
        for k in keys:
            if k not in cites_ok:
                warn.append(f"引用键 {k} 不在研究笔记本的文献卡片里，没有写进正文")
        text = text[:a].rstrip(" \t") + ((" [" + "; ".join("@" + k for k in good) + "]") if good else "") + text[b:]
    return _REF_TOKEN.sub(ref, text)


def _cite_order(paper: Dict[str, Any], cites_ok: set) -> Dict[str, int]:
    order: Dict[str, int] = {}
    for ch in paper["chapters"]:
        for b in ch["blocks"]:
            for k in _block_cites(b):
                if k in cites_ok:
                    order.setdefault(k, len(order) + 1)
    return order


def _ref_line(card: Dict[str, Any]) -> str:
    parts = [card.get("author") or "", f"({card['year']})" if card.get("year") else "", card.get("title") or "",
             card.get("venue") or "", f"doi:{card['doi']}" if card.get("doi") else ""]
    return ". ".join(str(p).strip().rstrip(".") for p in parts if p and str(p).strip()) + "."


def _yaml_str(s: str) -> str:
    return json.dumps(_one_line(s), ensure_ascii=False)


def to_markdown(paper: Dict[str, Any], cards: Dict[str, Dict[str, Any]],
                figs: Optional[Dict[str, str]] = None) -> Tuple[str, List[str], List[str]]:
    """Pandoc 风格的 Markdown：YAML 头（title / author / lang / bibliography）、$…$ 与 $$…$$ 公式、[@键] 引用、
    图片链接到 figures/。figs：{图键: 'png'|'svg'}，默认链接 SVG。返回 (文字, 引用到的键, 提示)。"""
    lang = paper.get("lang", "zh")
    zh = lang == "zh"
    num = numbering(paper)
    labels = num["labels"]
    warn: List[str] = [f"交叉引用 [[{k}]] 找不到对应的图、表或公式" for k in num["missing_refs"]]
    cites_ok = set(cards)
    order = _cite_order(paper, cites_ok)
    provs = {p["id"]: p for p in paper.get("provenance") or []}
    figs = figs or {}
    W = PREFIX[lang]
    P = lambda s: _pandoc_inline(s, labels, lang, cites_ok, warn)
    head = ["---", f"title: {_yaml_str(paper.get('title') or '')}"]
    if paper.get("author"):
        head.append(f"author: {_yaml_str(paper['author'])}")
    head += [f"lang: {'zh-CN' if zh else 'en-US'}", "bibliography: refs.bib", "link-citations: true"]
    abstract = next((c for c in paper["chapters"] if c["key"] == "abstract"), None)
    abs_lines: List[str] = []
    for b in (abstract or {}).get("blocks") or []:
        if b["type"] == "heading":
            abs_lines += [f"**{_one_line(b['text'])}**", ""]
        elif b["type"] == "paragraph" and b["text"].strip():
            abs_lines += [P(b["text"]), ""]
        elif b["type"] == "citation":
            good = [k for k in b.get("keys") or [] if k in cites_ok]
            if good:
                abs_lines += ["[" + "; ".join("@" + k for k in good) + "]", ""]
        elif b["type"] == "equation" and (b.get("latex") or "").strip():
            abs_lines += ["$$" + _eq_body(b["latex"]) + "$$", ""]
    if abs_lines:
        head.append("abstract: |")
        head += [("  " + x) if x else "" for x in "\n".join(abs_lines).strip().split("\n")]
    head += ["---", ""]
    out = head
    for ch in paper["chapters"]:
        if ch["key"] in ("references", "abstract"):
            continue
        out += [f"# {_one_line(ch['title'])}", ""]
        for b in ch["blocks"]:
            t = b["type"]
            prov = _prov_text(provs.get(b.get("prov")), lang)
            if t == "heading":
                out += [f"## {_one_line(b['text'])}", ""]
            elif t == "paragraph" and b["text"].strip():
                out += [P(b["text"]), ""]
            elif t == "citation":
                good = [k for k in b.get("keys") or [] if k in cites_ok]
                for k in b.get("keys") or []:
                    if k not in cites_ok:
                        warn.append(f"引用键 {k} 不在研究笔记本的文献卡片里，没有写进正文")
                if good:
                    out += ["[" + "; ".join("@" + k for k in good) + "]", ""]
            elif t == "equation":
                body = _eq_body(b.get("latex") or "")
                if not body:
                    continue
                n = labels.get(b["key"], {}).get("number")
                if _multiline(body):
                    body = "\\begin{aligned}\n" + body + "\n\\end{aligned}"
                out += ["$$", body + (f" \\qquad ({n})" if n else ""), "$$", ""]
            elif t == "figure":
                n = labels.get(b["key"], {}).get("number")
                cap = _one_line(f"{W['fig']} {n}  {P(b.get('caption') or '')}" + prov)
                if b.get("svg"):
                    ext = figs.get(b["key"], "svg")
                    out += [f"![{cap}](figures/{_fig_name(b['key'])}.{ext})", ""]
                else:
                    out += [f"*{cap}（此处放图）*" if zh else f"*{cap} (figure goes here)*", ""]
            elif t == "table":
                n = labels.get(b["key"], {}).get("number")
                cap = _one_line(f"{W['tab']} {n}  {P(b.get('caption') or '')}" + prov)
                heads, rows = b.get("headers") or [], b.get("rows") or []
                ncol = max([len(heads)] + [len(r) for r in rows] + [1])
                cell = lambda c: _one_line(P(str(c))).replace("|", "\\|")
                pad = lambda r: list(r) + [""] * (ncol - len(r))
                out += [f"Table: {cap}", "", "| " + " | ".join(cell(h) for h in pad(heads or [""] * ncol)) + " |",
                        "|" + "|".join([":---"] + [":---:"] * (ncol - 1)) + "|"]
                out += ["| " + " | ".join(cell(c) for c in pad(r)) + " |" for r in rows]
                if b.get("note"):
                    out += ["", f"*{_one_line(P(b['note']))}*"]
                out.append("")
    used_prov = [p for p in paper.get("provenance") or []
                 if any(b.get("prov") == p["id"] for ch in paper["chapters"] for b in ch["blocks"])]
    if used_prov:
        out += ["# " + ("可复现信息" if zh else "Reproducibility information") + " {.unnumbered}", ""]
        out += ["- " + _one_line(_prov_text(p, lang).strip(" （）()").replace("出处：", "").replace("Source: ", ""))
                for p in used_prov]
        out.append("")
    if order:
        ref_title = next(c["title"] for c in paper["chapters"] if c["key"] == "references")
        out += [f"# {ref_title} {{.unnumbered}}", "", "::: {#refs}", ":::", ""]
    return "\n".join(out), [k for k in order], list(dict.fromkeys(warn))


def _markdown_readme(lang: str, cjk: bool) -> str:
    eng = " --pdf-engine=xelatex -V CJKmainfont=\"Songti SC\"" if cjk else ""
    if lang == "en":
        lines = ["# Markdown paper (Pandoc flavour, exported from SPC Lab console)", "",
                 "- `paper.md`: YAML header (title, author, abstract, bibliography), `$…$` / `$$…$$` math, `[@key]` citations.",
                 "- `refs.bib`: the cited references; `figures/`: SVG (and PNG when the page drew them).", "",
                 "Convert with Pandoc (https://pandoc.org):", "",
                 "    pandoc paper.md --citeproc -o paper.docx",
                 "    pandoc paper.md --citeproc -s -o paper.tex",
                 f"    pandoc paper.md --citeproc{eng} -o paper.pdf", "",
                 "Add `--csl some-style.csl` for a journal's reference style. Typora, Obsidian and VS Code show the text "
                 "and math too (citations stay as [@key] there)."]
    else:
        lines = ["# Markdown 论文（Pandoc 风格，SPC 科研控制台导出）", "",
                 "- `paper.md`：YAML 头（题目、作者、摘要、参考文献文件）、`$…$` / `$$…$$` 公式、`[@键]` 引用。",
                 "- `refs.bib`：正文引用到的文献；`figures/`：图（SVG；网页画了位图时另有 PNG）。", "",
                 "用 Pandoc（https://pandoc.org）转换：", "",
                 "    pandoc paper.md --citeproc -o paper.docx",
                 "    pandoc paper.md --citeproc -s -o paper.tex",
                 f"    pandoc paper.md --citeproc{eng} -o paper.pdf", "",
                 "加 `--csl 某期刊.csl` 可换参考文献格式。Typora、Obsidian、VS Code 也能直接看正文和公式（引用显示为 [@键]）。"]
    return "\n".join(lines) + "\n"


# ====================================================================== Word
def to_docx(paper: Dict[str, Any], cards: Dict[str, Dict[str, Any]], pngs: Dict[str, bytes]) -> Tuple[bytes, List[str]]:
    """论文 → .docx 字节（模板和包结构见 paper_docx.py）。公式写成 Word 原生公式（OMML），转不了的按文字写入并提示。
    图需要网页先把 SVG 画成 PNG（pngs：图键 → PNG 字节）；文献按首次出现编号 [1]，文末列参考文献。"""
    from . import omml
    from . import paper_docx as D
    lang = paper.get("lang", "zh")
    zh = lang == "zh"
    num = numbering(paper)
    labels = num["labels"]
    warn: List[str] = [f"交叉引用 [[{k}]] 找不到对应的图、表或公式" for k in num["missing_refs"]]
    cites_ok = set(cards)
    order = _cite_order(paper, cites_ok)
    provs = {p["id"]: p for p in paper.get("provenance") or []}
    W = PREFIX[lang]
    seq_name = {"fig": "Figure", "tab": "Table", "eq": "Equation"}
    P = lambda s: _plain_inline(s, labels, lang, order, cites_ok, warn, md=True)
    body = [D.para(D.run(_one_line(paper.get("title") or "")), "Title")]
    if paper.get("author"):
        body.append(D.para(D.run(_one_line(paper["author"])), "Author"))
    media: List[Tuple[str, bytes, str]] = []

    def label_runs(kind: str, n: Optional[int]) -> str:
        return D.run(W[kind] + " ") + D.field(f"SEQ {seq_name[kind]} \\* ARABIC", str(n or "?"))

    for ch in paper["chapters"]:
        if ch["key"] == "references" or not ch["blocks"]:
            continue
        in_abs = ch["key"] == "abstract"
        text_style = "Abstract" if in_abs else "BodyText"
        body.append(D.para(D.run(_one_line(ch["title"])), "AbstractHeading" if in_abs else "Heading1"))
        for b in ch["blocks"]:
            t = b["type"]
            prov = _prov_text(provs.get(b.get("prov")), lang)
            if t == "heading":
                body.append(D.para(D.run(_one_line(b["text"]), bold=True), text_style, keep_next=True) if in_abs
                            else D.para(D.run(_one_line(b["text"])), "Heading2"))
            elif t == "paragraph" and b["text"].strip():
                for part in re.split(r"\n\s*\n", b["text"].strip()):
                    body.append(D.para(D.rich(P(part), warn), text_style))
            elif t == "citation":
                good = [str(order[k]) for k in b.get("keys") or [] if k in order]
                for k in b.get("keys") or []:
                    if k not in cites_ok:
                        warn.append(f"引用键 {k} 不在研究笔记本的文献卡片里，没有写进正文")
                if good:
                    body.append(D.para(D.run(f"[{', '.join(good)}]"), text_style))
            elif t == "equation":
                src = _eq_body(b.get("latex") or "")
                if not src:
                    continue
                n = labels.get(b["key"], {}).get("number")
                om = omml.to_omml(src, display=True)
                if om is None:
                    warn.append(f"公式 {b['key']} 有 Word 公式不支持的写法，按 LaTeX 文字写入（可在 Word 里用“公式 → LaTeX”转换）")
                    om = D.run(src, italic=True)
                body.append(D.equation_table(om, D.run("(") + D.field("SEQ Equation \\* ARABIC", str(n or "?")) + D.run(")")))
            elif t == "figure":
                if in_abs:
                    continue
                n = labels.get(b["key"], {}).get("number")
                png = pngs.get(b["key"])
                if png:
                    try:
                        w, h = D.png_size(png)
                    except ValueError:
                        png = None
                if png:
                    idx = len(media) + 1
                    rid = f"rIdImg{idx}"
                    media.append((f"media/image{idx}.png", png, rid))
                    body.append(D.para(D.drawing(rid, 100 + idx, f"figure {idx}", w, h), "Figure"))
                else:
                    body.append(D.para(D.run("〔此处插图：图未随导出提供 PNG，可从 LaTeX 或 Markdown 压缩包的 figures 文件夹插入 SVG〕" if zh
                                             else "[Figure: no PNG was included; insert the SVG from the figures folder of the "
                                                  "LaTeX or Markdown bundle]", italic=True), "Figure"))
                body.append(D.para(label_runs("fig", n) + D.run("  ") + D.rich(_one_line(P(b.get("caption") or "")), warn)
                                   + D.run(prov), "Caption"))
            elif t == "table":
                if in_abs:
                    continue
                n = labels.get(b["key"], {}).get("number")
                body.append(D.para(label_runs("tab", n) + D.run("  ") + D.rich(_one_line(P(b.get("caption") or "")), warn)
                                   + D.run(prov), "Caption", keep_next=True))
                body.append(D.three_line_table(b.get("headers") or [], b.get("rows") or [],
                                               lambda c, head: D.rich(_one_line(P(str(c))), warn, bold=head)))
                body.append(D.para(D.rich(_one_line(P(b.get("note") or "")), warn), "TableNote"))
    used_prov = [p for p in paper.get("provenance") or []
                 if any(b.get("prov") == p["id"] for ch in paper["chapters"] for b in ch["blocks"])]
    if order:
        body.append(D.para(D.run(next(c["title"] for c in paper["chapters"] if c["key"] == "references")), "HeadingUnnumbered"))
        for k, n in sorted(order.items(), key=lambda kv: kv[1]):
            body.append(D.para(D.run(f"[{n}]\t{_ref_line(cards[k])}"), "Bibliography"))
    if used_prov:
        body.append(D.para(D.run("可复现信息" if zh else "Reproducibility information"), "HeadingUnnumbered"))
        for p in used_prov:
            body.append(D.para(D.run(_one_line(_prov_text(p, lang).strip(" （）()").replace("出处：", "").replace("Source: ", ""))),
                               "Provenance"))
    data = D.package(body, media, _one_line(paper.get("title") or ""), _one_line(paper.get("author") or ""), lang)
    return data, list(dict.fromkeys(warn))


# ====================================================================== 打印预览（HTML，可在浏览器里另存为 PDF；不是交付稿）
def to_html(paper: Dict[str, Any], cards: Dict[str, Dict[str, Any]]) -> Tuple[str, List[str]]:
    import html as H
    lang = paper.get("lang", "zh")
    zh = lang == "zh"
    num = numbering(paper)
    labels = num["labels"]
    warn: List[str] = []
    cites_ok = set(cards)
    order = _cite_order(paper, cites_ok)
    provs = {p["id"]: p for p in paper.get("provenance") or []}
    W = PREFIX[lang]
    P = lambda s: _plain_inline(s, labels, lang, order, cites_ok, warn, md=True)

    def inline(s: str) -> str:
        out = []
        for is_math, seg in split_math(P(s)):
            if is_math:
                out.append(f'<span class="tex">{H.escape(seg)}</span>')
            else:
                e = H.escape(seg.replace("\\$", "$"))
                out.append(re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", e).replace("\n", "<br>"))
        return "".join(out)

    parts = [f'<h1 class="title">{H.escape(paper.get("title") or "")}</h1>']
    if paper.get("author"):
        parts.append(f'<p class="author">{H.escape(paper["author"])}</p>')
    sec = 0
    for ch in paper["chapters"]:
        if ch["key"] == "references" or not ch["blocks"]:
            continue
        if ch["key"] == "abstract":
            parts.append(f'<h2 class="abs">{H.escape(ch["title"])}</h2><div class="abstract">')
        else:
            sec += 1
            parts.append(f"<h2>{sec} {H.escape(ch['title'])}</h2>")
        for b in ch["blocks"]:
            t = b["type"]
            prov = H.escape(_prov_text(provs.get(b.get("prov")), lang))
            if t == "heading":
                parts.append(f"<h3>{H.escape(b['text'])}</h3>")
            elif t == "paragraph" and b["text"].strip():
                parts += [f"<p>{inline(x)}</p>" for x in re.split(r"\n\s*\n", b["text"].strip())]
            elif t == "citation":
                good = [str(order[k]) for k in b.get("keys") or [] if k in order]
                if good:
                    parts.append(f"<p>[{', '.join(good)}]</p>")
            elif t == "equation" and (b.get("latex") or "").strip():
                n = labels.get(b["key"], {}).get("number")
                parts.append(f'<div class="eq"><span class="tex">{H.escape(_eq_body(b["latex"]))}</span><span class="eqn">({n})</span></div>')
            elif t == "figure":
                n = labels.get(b["key"], {}).get("number")
                parts.append(f'<div class="fig">{b.get("svg") or ""}<p class="cap">{W["fig"]} {n}　{inline(b.get("caption") or "")}{prov}</p></div>')
            elif t == "table":
                n = labels.get(b["key"], {}).get("number")
                heads = "".join(f"<th>{inline(str(h))}</th>" for h in b.get("headers") or [])
                rows = "".join("<tr>" + "".join(f"<td>{inline(str(c))}</td>" for c in r) + "</tr>" for r in b.get("rows") or [])
                note = f'<p class="note">{inline(b["note"])}</p>' if b.get("note") else ""
                parts.append(f'<p class="cap">{W["tab"]} {n}　{inline(b.get("caption") or "")}{prov}</p>'
                             f"<table>{'<tr>' + heads + '</tr>' if heads else ''}{rows}</table>{note}")
        if ch["key"] == "abstract":
            parts.append("</div>")
    if order:
        parts.append(f"<h2>{H.escape(next(c['title'] for c in paper['chapters'] if c['key'] == 'references'))}</h2>")
        parts += [f'<p class="ref">[{n}] {H.escape(_ref_line(cards[k]))}</p>' for k, n in sorted(order.items(), key=lambda kv: kv[1])]
    css = ("@page{size:A4;margin:25mm}body{font-family:'Times New Roman','Songti SC',SimSun,serif;color:#111;max-width:760px;"
           "margin:24px auto;line-height:1.6;font-size:15px}h1.title{text-align:center;font-size:24px}.author{text-align:center}"
           "h2{font-size:18px;margin-top:26px;page-break-after:avoid}h2.abs{text-align:center;font-size:16px}"
           ".abstract{margin:0 6%;font-size:14px}h3{font-size:16px;page-break-after:avoid}p{text-align:justify}"
           ".tex{font-family:Menlo,Consolas,monospace;font-size:13px;color:#24476b}"
           ".eq{display:flex;justify-content:center;align-items:center;margin:10px 0;position:relative}.eqn{position:absolute;right:0}"
           ".fig{text-align:center;page-break-inside:avoid;margin:12px 0}.fig svg{max-width:100%;height:auto}"
           ".cap{text-align:center;font-size:13px;margin:4px 0 12px}table{border-collapse:collapse;margin:4px auto 8px;font-size:13px;"
           "border-top:2px solid #000;border-bottom:2px solid #000}th{border-bottom:1px solid #000}th,td{padding:3px 10px;text-align:center}"
           ".note{font-size:12px;text-align:center}.ref{padding-left:2em;text-indent:-2em;margin:3px 0;font-size:13px}"
           ".banner{background:#fff7e0;border:1px solid #e8d49a;padding:6px 10px;font-size:12px}@media print{.banner{display:none}body{margin:0}}")
    banner = ("这是打印预览（PDF 预览），不是交付稿：公式显示为 LaTeX 写法。正式稿请导出 LaTeX、Word 或 Markdown。"
              "在打印窗口里选“存储为 PDF”可得到预览用的 PDF。" if zh else
              "This is a print preview (PDF preview), not a deliverable: equations are shown as LaTeX source. Export LaTeX, "
              "Word or Markdown for the real manuscript. Choose “Save as PDF” in the print dialog for a preview PDF.")
    doc = (f'<!DOCTYPE html><html lang="{"zh-CN" if zh else "en"}"><head><meta charset="utf-8">{svgsafe.PREVIEW_CSP_META}'
           f"<title>{H.escape(paper.get('title') or 'paper')}</title><style>{css}</style></head><body>"
           f'<p class="banner">{banner}</p>' + "\n".join(parts) + "</body></html>")
    return doc, list(dict.fromkeys(warn))


# ====================================================================== 导出入口
FORMATS = ("latex", "markdown", "docx", "preview")


def _rasters(req_rasters: Any) -> Dict[str, Dict[str, bytes]]:
    """网页画好的位图：{图键: {png?: base64, jpeg?: base64}} → 字节（检查格式）。"""
    out: Dict[str, Dict[str, bytes]] = {}
    if req_rasters in (None, ""):
        return out
    if not isinstance(req_rasters, dict) or len(req_rasters) > 200:
        raise bad_request("图片（最多 200 张）")
    for k, v in req_rasters.items():
        if not isinstance(k, str) or not _KEY_RE.match(k) or not isinstance(v, dict):
            continue
        d: Dict[str, bytes] = {}
        if v.get("png"):
            png = report._b64(v["png"], "图片")
            report.png_size(png)
            d["png"] = png
        if v.get("jpeg"):
            jpg = report._b64(v["jpeg"], "图片")
            report.jpeg_info(jpg)
            d["jpeg"] = jpg
        if d:
            out[k] = d
    return out


def _fname(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\s]+', "_", s or "").strip("._")
    return (s or "paper")[:80]


def _figs(paper: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [b for ch in paper["chapters"] for b in ch["blocks"] if b["type"] == "figure" and b.get("svg")]


def latex_files(paper: Dict[str, Any], cards: Dict[str, Dict[str, Any]], rs: Dict[str, Dict[str, bytes]],
                dpi: float = 300) -> Tuple[Dict[str, bytes], Dict[str, Any]]:
    """LaTeX 项目的全部文件 {相对路径: 字节}（Overleaf 可直接上传）和附带信息 {text, bib, cited, warnings}。
    位图优先用 PNG（无损，线图清楚）；只有 JPEG 时包成 PDF。"""
    kinds: Dict[str, str] = {}
    files: Dict[str, bytes] = {}
    for b in _figs(paper):
        name = _fig_name(b["key"])
        files[f"figures/{name}.svg"] = b["svg"].encode("utf-8")
        r = rs.get(b["key"]) or {}
        if r.get("png"):
            files[f"figures/{name}.png"] = r["png"]
            kinds[b["key"]] = "png"
        elif r.get("jpeg"):
            w, h, comps = report.jpeg_info(r["jpeg"])
            files[f"figures/{name}.pdf"] = report._pdf_with_image(r["jpeg"], w, h, comps, w * 72.0 / dpi, h * 72.0 / dpi,
                                                                  b.get("caption") or name)
            kinds[b["key"]] = "pdf"
    tex, used, warn = to_latex(paper, cards, kinds)
    bib = bib_for(used, cards)
    cjk = _needs_cjk(paper)
    out: Dict[str, bytes] = {"main.tex": tex.encode("utf-8"),
                             "refs.bib": (bib or "% 正文没有引用文献\n").encode("utf-8")}
    if cjk:
        out["latexmkrc"] = LATEXMKRC.encode("utf-8")
    n_png = sum(1 for v in kinds.values() if v == "png")
    n_pdf = sum(1 for v in kinds.values() if v == "pdf")
    out["README.md"] = _latex_readme(paper.get("lang", "zh"), cjk, n_png, n_pdf, len(_figs(paper)) - len(kinds),
                                     len(used)).encode("utf-8")
    out.update(files)
    return out, {"text": tex, "bib": bib, "cited": used, "warnings": warn}


def markdown_files(paper: Dict[str, Any], cards: Dict[str, Dict[str, Any]],
                   rs: Dict[str, Dict[str, bytes]]) -> Tuple[Dict[str, bytes], Dict[str, Any]]:
    figs = {b["key"]: ("png" if (rs.get(b["key"]) or {}).get("png") else "svg") for b in _figs(paper)}
    md, used, warn = to_markdown(paper, cards, figs)
    out: Dict[str, bytes] = {"paper.md": md.encode("utf-8"),
                             "refs.bib": (bib_for(used, cards) or "% 正文没有引用文献\n").encode("utf-8"),
                             "README.md": _markdown_readme(paper.get("lang", "zh"), _needs_cjk(paper)).encode("utf-8")}
    for b in _figs(paper):
        out[f"figures/{_fig_name(b['key'])}.svg"] = b["svg"].encode("utf-8")
        png = (rs.get(b["key"]) or {}).get("png")
        if png:
            out[f"figures/{_fig_name(b['key'])}.png"] = png
    return out, {"text": md, "cited": used, "warnings": warn}


def _zip(files: Dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in files.items():
            z.writestr(k, v)
    return buf.getvalue()


def export(paper: Dict[str, Any], fmt: str, rasters: Any = None, dpi: Any = 300) -> Dict[str, Any]:
    """fmt：latex（默认推荐，Overleaf 压缩包）| markdown（Pandoc 压缩包）| docx（Word）| preview（打印预览 HTML，不是交付稿）。"""
    if fmt not in FORMATS:
        raise InputError("导出格式须为 latex、markdown、docx 或 preview（PDF 预览）")
    paper, _ = clean_paper(paper)
    cards = card_map()
    rs = _rasters(rasters)
    base = _fname(paper.get("title") or "paper")
    d = float(dpi) if isinstance(dpi, (int, float)) and 72 <= dpi <= 1200 else 300.0
    b64 = lambda data: base64.b64encode(data).decode("ascii")
    if fmt == "latex":
        files, info = latex_files(paper, cards, rs, d)
        data = _zip(files)
        return {"filename": base + "_latex.zip", "mime": "application/zip", "base64": b64(data), "bytes": len(data),
                "warnings": info["warnings"], "cited": info["cited"], "text": info["text"], "bib": info["bib"],
                "files": sorted(files)}
    if fmt == "markdown":
        files, info = markdown_files(paper, cards, rs)
        data = _zip(files)
        return {"filename": base + "_markdown.zip", "mime": "application/zip", "base64": b64(data), "bytes": len(data),
                "warnings": info["warnings"], "cited": info["cited"], "text": info["text"], "files": sorted(files)}
    if fmt == "docx":
        data, warn = to_docx(paper, cards, {k: v["png"] for k, v in rs.items() if v.get("png")})
        missing = [b["key"] for b in _figs(paper) if not (rs.get(b["key"]) or {}).get("png")]
        if missing:
            warn.append(f"有 {len(missing)} 张图没有随导出提供 PNG，Word 里留了占位说明")
        return {"filename": base + ".docx", "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "base64": b64(data), "bytes": len(data), "warnings": warn}
    html_doc, warn = to_html(paper, cards)
    data = html_doc.encode("utf-8")
    return {"filename": base + "_preview.html", "mime": "text/html", "base64": b64(data), "bytes": len(data),
            "warnings": warn, "html": html_doc}


def project_files(paper: Dict[str, Any], cards: Optional[Dict[str, Dict[str, Any]]] = None) -> Tuple[List[Tuple[str, bytes]], List[str]]:
    """整个项目导出时，一篇论文的可编辑版本：latex/（Overleaf 项目）、markdown/（Pandoc）、Word。
    服务端没有位图，图在 LaTeX 里留占位（转成同名 PDF 后自动换上）、在 Markdown 里链接 SVG、在 Word 里留占位。
    返回 ([(相对路径, 字节)], 提示)。"""
    clean, _ = clean_paper(paper)
    if cards is None:
        cards = card_map()
    out: List[Tuple[str, bytes]] = []
    files, info = latex_files(clean, cards, {})
    out += [("latex/" + k, v) for k, v in files.items()]
    files, info2 = markdown_files(clean, cards, {})
    out += [("markdown/" + k, v) for k, v in files.items()]
    data, warn = to_docx(clean, cards, {})
    out.append((_fname(clean.get("title") or "paper") + ".docx", data))
    return out, list(dict.fromkeys(info["warnings"] + info2["warnings"] + warn))
