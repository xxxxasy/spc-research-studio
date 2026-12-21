"""知识库的公共部分：常量、文件路径、卡片小节、头信息（简化 YAML）的读写。"""
from __future__ import annotations

import json
import re
import threading

from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .. import securestore


FORMAT_VERSION = 1
DISTILL_VERSION = 2   # 2：规则按每个取值分别计数（value_support），排除标为“测试/排除”的卡片
PROMPT_VERSION = "card-v1"
ASK_PROMPT_VERSION = "ask-v1"
MIN_SUPPORT = 2                    # 至少几篇论文支持才提炼成规则
MAX_PDF_BYTES = 40 * 1024 * 1024   # 每篇 PDF 上限
MAX_TEXT_CHARS = 3_000_000         # 粘贴文字上限（只取片段，不保存全文）
MAX_CARD_BYTES = 256 * 1024
MAX_QUEUE = 500
SNIPPET_BUDGET = 9000              # 每篇论文交给 AI 的片段总字数
SUMMARY_CHARS = 600                # 问答时每张卡片摘要的字数上限
MAX_ASK_CARDS = 6
AI_OUTPUT_TOKENS = 3000            # 入库时估计的回答长度
PRIOR_WEIGHT = 0.3                 # 文献先验案例在 kNN 里的权重（你自己的案例为 1）
SOURCES = ("builtin", "upload", "repro", "manual", "zotero", "obsidian", "refs")   # 后三个见 refimport.py
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
PENDING = "待补全"

_LOCK = threading.RLock()


# ====================================================================== 路径
def _home() -> Path:
    from ..resources import user_home   # 当前账号的数据目录（单用户时就是 SPC_LAB_HOME，默认 ~/.spc-lab）
    return user_home()


def kb_dir() -> Path:
    return _home() / "knowledge"


def cards_dir() -> Path:
    return kb_dir() / "cards"


def cache_dir() -> Path:
    return kb_dir() / "cache"


def queue_file() -> Path:
    return kb_dir() / "queue.json"


def distilled_file() -> Path:
    return kb_dir() / "distilled.json"


def excluded_file() -> Path:
    """标为“测试 / 排除”的卡片编号（旁挂文件，不改卡片内容；内置卡片也能标）。"""
    return kb_dir() / "excluded.json"


def builtin_dir() -> Optional[Path]:
    """仓库里的 docs/knowledge/papers（与 advice_rules 同一个查找方式，也认 SPC_LAB_KNOWLEDGE）；找不到返回 None。"""
    try:
        from .. import advice_rules
        return advice_rules.knowledge_dir()
    except Exception:
        return None


def _atomic_write(path: Path, text: str) -> None:
    securestore.write_text(path, text)   # 先写临时文件再替换；登录并加密时写成密文


def safe_id(raw: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", str(raw or "")).strip("-._")
    s = re.sub(r"-{2,}", "-", s)[:80].strip("-._")
    return s


# ====================================================================== 小节
SECTIONS: List[Tuple[str, str]] = [
    ("data_structure", "数据结构"), ("problem", "研究问题"), ("innovation", "创新点"),
    ("method", "方法与统计量设计"), ("limits", "控制限"), ("simulation", "模拟设计"), ("empirical", "实证设计"),
    ("experiment", "实验设计思路"), ("ideas", "巧思与可借鉴之处"), ("limitations", "局限性"),
    ("patterns", "可复用做法"), ("repro", "复现要点"), ("console", "与本控制台的关系"),
]
SECTION_TITLE = dict(SECTIONS)
SECTION_KEY = {v: k for k, v in SECTIONS}
SECTION_ALIASES = {"巧思": "ideas", "可借鉴": "ideas", "局限": "limitations", "实验设计": "experiment",
                   "统计量": "method", "方法": "method", "模拟": "simulation", "实证": "empirical", "复现": "repro",
                   "可复用": "patterns", "研究问题": "problem", "创新": "innovation", "数据": "data_structure",
                   "控制限": "limits", "控制台": "console"}
FRONT_ORDER = ["id", "title", "authors", "year", "venue", "doi", "arxiv", "arxiv_url", "charts", "baselines",
               "data_type", "dimension", "autocorrelation", "nonnormal", "arl0", "limit_style", "limit_methods",
               "shift_grid", "shift_units", "fault_types", "replications", "metrics", "datasets", "phase1",
               "topics", "code_available", "card_confidence", "source", "status", "content_hash", "created", "updated"]


def section_key(heading: str) -> Optional[str]:
    h = heading.strip()
    if h in SECTION_KEY:
        return SECTION_KEY[h]
    for k, v in SECTION_ALIASES.items():
        if k in h:
            return v
    return None


# ====================================================================== 头信息（简化 YAML）
def _strip_comment(v: str) -> str:
    """去掉行尾的 # 注释（引号、方括号里的 # 保留）。"""
    q, depth = None, 0
    for i, ch in enumerate(v):
        if q:
            if ch == q and v[i - 1] != "\\":
                q = None
        elif ch in "\"'":
            q = ch
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        elif ch == "#" and depth <= 0 and (i == 0 or v[i - 1].isspace()):
            return v[:i].rstrip()
    return v.strip()


def _scalar(v: str) -> Any:
    v = v.strip()
    if not v:
        return ""
    if v[0] == '"' and v.endswith('"') and len(v) >= 2:
        try:
            return json.loads(v)
        except ValueError:
            return v[1:-1]
    if v[0] == "'" and v.endswith("'") and len(v) >= 2:
        return v[1:-1].replace("''", "'")
    if re.fullmatch(r"-?\d{1,9}", v):
        return int(v)
    if re.fullmatch(r"-?\d+\.\d+", v) and not re.fullmatch(r"\d{4}\.\d{4,5}", v):
        try:
            return float(v)
        except ValueError:
            return v
    if v in ("null", "~"):
        return ""
    return v


def _flow_list(v: str) -> List[Any]:
    try:
        x = json.loads(v)
        if isinstance(x, list):
            return [i for i in x if isinstance(i, (str, int, float)) and not isinstance(i, bool)]
    except ValueError:
        pass
    inner = v.strip()[1:-1]
    out, cur, q = [], "", None
    for ch in inner:
        if q:
            cur += ch
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
            cur += ch
        elif ch == ",":
            out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur)
    return [_scalar(s) for s in out if s.strip()]


def parse_front_matter(text: str) -> Tuple[Dict[str, Any], str]:
    """返回 (头信息, 正文)。没有头信息时头信息为空字典。"""
    t = text.lstrip("\ufeff")
    if not t.startswith("---"):
        return {}, t
    m = re.search(r"\n---[ \t]*(\n|$)", t[3:])
    if not m:
        return {}, t
    block = t[3:3 + m.start()]
    body = t[3 + m.end():]
    out: Dict[str, Any] = {}
    last = None
    for line in block.splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        li = re.match(r"^\s+-\s+(.*)$", line)
        if li and last is not None:
            if not isinstance(out.get(last), list):
                out[last] = []
            out[last].append(_scalar(_strip_comment(li.group(1))))
            continue
        km = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$", line)
        if not km:
            continue
        key, val = km.group(1), _strip_comment(km.group(2))
        last = key
        if val.startswith("["):
            out[key] = _flow_list(val)
        else:
            out[key] = _scalar(val)
    return out, body


def _yaml_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return str(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_yaml_value(x) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False)


def dump_front_matter(front: Dict[str, Any]) -> str:
    keys = [k for k in FRONT_ORDER if k in front] + sorted(k for k in front if k not in FRONT_ORDER)
    lines = ["---"]
    for k in keys:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
            continue
        v = front[k]
        if v is None:
            continue
        lines.append(f"{k}: {_yaml_value(v)}")
    lines.append("---")
    return "\n".join(lines) + "\n"


def parse_sections(body: str) -> "OrderedDict[str, str]":
    """“## 标题”切分正文；第一个“# 标题”之前与之间的文字不算小节。"""
    out: "OrderedDict[str, str]" = OrderedDict()
    cur, buf = None, []
    for line in body.splitlines():
        m = re.match(r"^##\s+(.+?)\s*#*\s*$", line)
        if m and not line.startswith("###"):
            if cur is not None:
                out[cur] = "\n".join(buf).strip()
            cur, buf = m.group(1).strip(), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out[cur] = "\n".join(buf).strip()
    # 去掉模板里的 HTML 注释
    for k in list(out):
        out[k] = re.sub(r"<!--.*?-->", "", out[k], flags=re.S).strip()
    return out


def _h1(body: str) -> str:
    m = re.search(r"^#\s+(.+)$", body, re.M)
    return m.group(1).strip() if m else ""
