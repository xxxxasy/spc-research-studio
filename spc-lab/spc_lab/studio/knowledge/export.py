"""导出卡片总表与压缩包。"""
from __future__ import annotations

import base64
import io
import time
import zipfile

from typing import Any, Dict, List

from .. import securestore
from ..api import InputError
from ._base import cards_dir
from .features import DATA_TYPES
from .cards import _read_dir
from .distill import _chart_name, observations


# ====================================================================== 导出
def index_markdown(cl: List[Dict[str, Any]], title: str = "知识卡片总表") -> str:
    lines = [f"# {title}", "", f"共 {len(cl)} 张卡片（由 SPC 科研控制台生成，{time.strftime('%Y-%m-%d')}）。", "",
             "| id | 年份 | 题目 | 数据类型 | 方法 | 来源 | 状态 |", "|---|---|---|---|---|---|---|"]
    esc = lambda s: str(s).replace("|", "\\|").replace("\n", " ")
    for c in sorted(cl, key=lambda c: (str(c["year"]), c["id"])):
        f = c["features"]
        lines.append(f"| [{esc(c['id'])}](cards/{c['id']}.md) | {c['year']} | {esc(c['title'])} | "
                     f"{DATA_TYPES.get(f['data_type'], '')} | {esc('、'.join(_chart_name(k) for k in f['charts'][:4]))} | "
                     f"{c['source']} | {esc(c['status'] or '')} |")
    obs = observations(cl)
    if obs:
        lines += ["", "## 跨论文观察（自动生成）", ""]
        lines += [f"{i}. {o['zh']}" for i, o in enumerate(obs, 1)]
    return "\n".join(lines) + "\n"


def export_zip() -> Dict[str, Any]:
    user = list(_read_dir(cards_dir(), False).values())
    if not user:
        raise InputError("还没有你自己的卡片可导出（内置卡片在仓库的 docs/knowledge/papers/ 里）")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for c in user:
            p = cards_dir() / c["file"]
            try:
                z.writestr(f"cards/{c['id']}.md", securestore.read_text(p))
            except (OSError, UnicodeDecodeError, ValueError):
                continue
        z.writestr("index.md", index_markdown(user))
    data = buf.getvalue()
    return {"name": f"文献知识库_{time.strftime('%Y%m%d')}.zip", "base64": base64.b64encode(data).decode("ascii"),
            "count": len(user), "bytes": len(data)}
