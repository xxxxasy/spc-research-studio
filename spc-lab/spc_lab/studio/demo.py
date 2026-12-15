"""演示模式：给“不用安装、浏览器打开就能用”的在线演示站用。

打开方式：环境变量 SPC_LAB_DEMO=1（浏览器里的 Pyodide 演示和 Hugging Face Spaces 的容器都这样设置）。

演示模式下：
- 拒绝需要联网或读本机文件的功能，并给出清楚的提示：AI 助手（以及所有调用 AI 的功能）、联网查文献、
  本机 Zotero、Obsidian 知识库；
- 不保存 AI 密钥（多人共用的演示站绝不能把某个访客的密钥存下来给别人用）；
- 缩小计算规模和上传上限，让演示站保持响应；
- 提供 dispatch()：不开网页服务、直接按网址调用 server.ROUTES / GET_ROUTES 里的处理函数，
  返回与网页服务相同的状态码和 JSON（浏览器里的 Pyodide 演示就是这样运行控制台的）。
"""
from __future__ import annotations

import json
import os
import traceback
from typing import Any, Dict, Optional, Tuple, Type

ENV = "SPC_LAB_DEMO"

BANNER = {
    "zh": "在线演示：数据只存在你的浏览器里，刷新即清空；AI 功能需要在本机版使用",
    "en": "Online demo: your data stays in this browser tab and is cleared on reload; AI features need the desktop version",
}

# 放在多人共用的服务器上（Hugging Face Spaces 等，SPC_LAB_DEMO_SHARED=1）时的横幅
SHARED_BANNER = {
    "zh": "在线演示（共用服务器）：所有访客共用同一份数据，会定期清空，请不要上传私密数据；AI 功能需要在本机版使用",
    "en": "Online demo (shared server): all visitors share the same data, which is cleared regularly; do not upload "
          "private data. AI features need the desktop version",
}

# 每类功能在演示站里的提示
FEATURES: Dict[str, str] = {
    "ai": "在线演示不提供 AI 功能（不能保存密钥、也不代你联网调用 AI 服务）。请下载本机版，在“AI 助手”页填写你自己的密钥后使用。",
    "litcheck": "在线演示不能联网查文献。请在本机版里打开“联网查文献”使用。",
    "zotero": "在线演示连不到你电脑上的 Zotero。请在本机版里使用 Zotero 导入，或者上传 Zotero 导出的 CSL JSON / RIS / BibTeX 文件。",
    "obsidian": "在线演示不能读你电脑上的 Obsidian 知识库文件夹。请在本机版里使用。",
    "download": "在线演示不能替你下载公开数据集：请点数据集旁的下载链接，把文件存到自己的电脑，"
                "再用“导入文件”导入（演示版单个文件上限 5 MB），或者下载本机版使用。",
    "desktop": "在线演示不能使用桌面版功能（打开本机文件夹、后台运行等）。请下载本机版。",
}

# 演示站的计算规模上限（本机版不受影响）
DEMO_LIMITS = {"length": 2000, "n_cal": 5000, "n_val": 5000, "n_oc": 5000, "charts": 6, "deltas": 10, "dim": 10}
DEMO_MAX_UPLOAD = 5 * 1024 * 1024


def enabled() -> bool:
    return os.environ.get(ENV, "").strip().lower() in ("1", "true", "yes", "on")


def shared() -> bool:
    return enabled() and os.environ.get(ENV + "_SHARED", "").strip().lower() in ("1", "true", "yes", "on")


def message(feature: str) -> str:
    return FEATURES.get(feature, FEATURES["desktop"])


def guard(feature: str, error: Optional[Type[Exception]] = None) -> None:
    """演示模式下拒绝这个功能：抛出调用方模块自己的错误类型（默认 InputError，网页显示为 400 和提示文字）。"""
    if not enabled():
        return
    if error is None:
        from .api import InputError as error
    raise error(message(feature))


def apply_caps() -> bool:
    """演示模式下缩小计算规模和上传上限（只缩小，不放大；可重复调用）。返回是否生效。"""
    if not enabled():
        return False
    from . import api, importer
    for k, v in DEMO_LIMITS.items():
        if k in api.LIMITS:
            api.LIMITS[k] = min(api.LIMITS[k], v)
    importer.MAX_UPLOAD = min(importer.MAX_UPLOAD, DEMO_MAX_UPLOAD)
    return True


def status() -> Dict[str, Any]:
    """GET /api/demo/status：网页据此显示演示横幅、隐藏不可用的功能。"""
    on = enabled()
    return {"demo": on, "shared": shared(), "banner": (SHARED_BANNER if shared() else BANNER) if on else None,
            "disabled": sorted(FEATURES) if on else [], "messages": FEATURES if on else {},
            "limits": DEMO_LIMITS if on else None,
            "max_upload_mb": (DEMO_MAX_UPLOAD // 1024 // 1024) if on else None}


# ====================================================================== 不开网页服务，直接调用接口
def _json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def dispatch(method: str, path: str, body: Any = None, filename: str = "") -> Tuple[int, str]:
    """按网址调用控制台接口，返回 (状态码, JSON 文字)，状态码含义与 server.py 的网页服务一致。

    method: "GET" / "POST"；path: 例如 "/api/stats/chart"（可带 ?查询串，会被忽略）；
    body: POST 的 JSON 文字、bytes 或已解析的 dict；上传文件（/api/data/upload）时是文件内容 bytes。
    """
    from . import api, server
    path = (path or "").split("?", 1)[0].split("#", 1)[0]
    method = (method or "GET").upper()
    try:
        if method == "GET":
            fn = server.GET_ROUTES.get(path)
            if fn is None:
                return 404, _json({"error": "没有这个页面"})
            return 200, _json(fn())
        if method != "POST":
            return 405, _json({"error": "不支持的请求方式"})
        if path == "/api/data/upload":
            data = bytes(body or b"")
            from . import importer
            if not 0 < len(data) <= importer.MAX_UPLOAD:
                return 413, _json({"error": f"文件为空或超过 {importer.MAX_UPLOAD // 1024 // 1024} MB"})
            return 200, _json(api.data_upload(data, str(filename or "")[:200]))
        fn = server.ROUTES.get(path)
        if fn is None:
            return 404, _json({"error": "没有这个接口"})
        if isinstance(body, (bytes, bytearray, memoryview)):
            body = bytes(body).decode("utf-8")
        limit = server.BIG_BODY.get(path, server.MAX_BODY)
        if isinstance(body, str):
            if not 0 < len(body.encode("utf-8")) <= limit:
                return 413, _json({"error": "请求体为空或过大"})
            req = json.loads(body)
        else:
            req = body
        if not isinstance(req, dict):
            raise api.InputError("请求须为 JSON 对象")
        return 200, _json(fn(req))
    except (api.InputError, json.JSONDecodeError, UnicodeDecodeError) as e:
        return 400, _json({"error": str(e)})
    except RuntimeError as e:
        return 422, _json({"error": str(e)})
    except Exception as e:   # 程序错误：打印详情，网页显示简要信息
        traceback.print_exc()
        return 500, _json({"error": f"计算出错：{type(e).__name__}: {e}"})


def boot() -> Dict[str, Any]:
    """浏览器演示启动时调用一次：开启限制、载入示例数据，返回接口清单（给 JS 端核对）。"""
    from . import samples, server
    apply_caps()
    try:
        added = samples.load_samples()
    except Exception as e:   # 示例数据失败不影响使用
        added = []
        print("示例数据没有载入：", e)
    return {"added": len(added or []), "post": sorted(server.ROUTES), "get": sorted(server.GET_ROUTES)}


# 模块导入时：演示模式下立即缩小计算规模（Hugging Face 容器里由 server 导入本模块）
apply_caps()
