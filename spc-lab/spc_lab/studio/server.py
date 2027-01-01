"""SPC 科研控制台的本地网页服务（只用 Python 标准库）。

    python -m spc_lab.studio            # 启动并自动打开浏览器
    python -m spc_lab.studio --port 0   # 随机端口

只监听本机 127.0.0.1；拒绝其他主机名（防 DNS 重绑定）和跨站来源的请求；请求体上限 64 KB（报告、项目文件和研究笔记本的大请求除外）。
登录（auth.py）：本机默认不需要；设置了密码或服务器多用户模式（SPC_LAB_MULTIUSER=1）时，先登录才能用，
每个请求都在登录账号自己的数据目录和数据密钥下处理（resources.use_account）。
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import socketserver
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from urllib.parse import unquote

from ..blas_env import limit_blas_threads

limit_blas_threads()   # 在导入 numpy 之前（下面的模块会导入它）；已设置的不覆盖，见 blas_env.py

from . import (analysis, api, assistant, auth, causal_api, cc_api, compare, demo, health_api, knowledge, knowledge_api, method_api, diagram, draft, importer, library, notebook, paper_api, phase1_api, profile, projectx, quality_api, refimport, report, repro_api,
               roadmap, samples, securestore, structures, sweep)
from . import realcases
from . import desktop_io
from . import update_api
from . import startup   # 启动时在后台把保存过的数据集等放回内存（窗口先出来）
from . import simfigs
from . import nnarch_api
from . import ml_api
from . import jobs
from . import ai_usage
from . import ai_delete
from . import page_drive
from . import interpret_api
from . import local_plugins
from . import plugin_guard
from . import ai_cache
from . import privacy
from . import datapreview
from . import timemerge_api
from . import datacode_api
from . import errmap

STATIC = Path(__file__).resolve().parent / "static"
log = logging.getLogger("spc_lab.studio.server")
INTERNAL_ERROR = errmap.INTERNAL_ERROR


def _internal_error(what: str = "") -> Dict[str, Any]:
    """程序错误：完整的出错位置写进日志（带一个短编号），网页只显示通用提示和编号（不回显可能含文件路径的原始信息）。"""
    return errmap.internal_error(what)


def _build_id() -> str:
    """本版网页文件的指纹（static 目录里所有文件内容的 SHA-1 前 12 位）。桌面版启动时用它认出“后台还开着的旧版本”，
    免得新装的程序打开旧服务、看到旧界面。"""
    import hashlib
    h = hashlib.sha1()
    try:
        for f in sorted(STATIC.iterdir()):
            if f.is_file():
                h.update(f.name.encode("utf-8"))
                h.update(f.read_bytes())
    except OSError:
        return "unknown"
    return h.hexdigest()[:12]


BUILD_ID = _build_id()
# 导入的数据文件太大时的办法（不是“少放几张图”）
UPLOAD_TOO_BIG_HOW = "请把数据拆成几个文件分别导入，或者只留需要的列和行、另存为 .xlsx（通常小很多）再导入。"
MAX_BODY = 64 * 1024
# 带图片的报告和项目文件可以更大（仍只在本机传输）
BIG_BODY = {"/api/report/docx": 60 * 1024 * 1024, "/api/report/figure_pdf": 20 * 1024 * 1024,
            "/api/project/import": 120 * 1024 * 1024, "/api/report/draft": 4 * 1024 * 1024,
            "/api/ai/report": 4 * 1024 * 1024, "/api/ai/chat": 1024 * 1024, **notebook.BIG_BODY, **method_api.BIG_BODY,
            **paper_api.BIG_BODY, **profile.BIG_BODY, **projectx.BIG_BODY, **repro_api.BIG_BODY, **knowledge_api.BIG_BODY, **refimport.BIG_BODY, **roadmap.BIG_BODY,
            "/api/library/save": 1024 * 1024, "/api/library/rename": 1024 * 1024, **interpret_api.BIG_BODY, **local_plugins.BIG_BODY, **plugin_guard.BIG_BODY, **desktop_io.BIG_BODY}
DRAIN_MAX = 256 * 1024 * 1024   # 超过上限的请求体：这么大以内的先读掉丢弃再回 413（免得连接被重置、网页收不到提示）
BODY_TIMEOUT = 20               # 读请求体时每次等待的秒数：发得比 Content-Length 少的连接 20 秒后关掉
DRAIN_SECONDS = 30              # 拒收的请求体最多花这么久读掉丢弃（云端较慢的 Intel Mac 上 25 MB 10 秒读不完，连接被重置，网页收不到提示）


def _size_text(n: int) -> str:
    if n >= 1024 * 1024:
        v = n / 1024 / 1024
        return f"{v:.0f} MB" if v >= 10 or v == int(v) else f"{v:.1f} MB"
    if n >= 1024:
        return f"{max(1, round(n / 1024))} KB"
    return f"{n} 字节"


ROUTES: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {
    "/api/path": api.path_demo,
    "/api/arl": api.arl_study,
    "/api/data/simulate": api.data_simulate,
    "/api/data/preview": api.data_preview,
    "/api/data/delete": api.data_delete,
    "/api/data/export": api.data_export,
    "/api/data/import": api.data_import,
    "/api/data/transform": api.data_transform,
    **timemerge_api.ROUTES,   # 按时间合并几份数据（生成新数据集）
    "/api/data/code_run": datacode_api.code_run,          # 用代码处理数据（受限的子进程里运行，结果存成新数据集）
    "/api/data/code_runs": datacode_api.code_runs,
    "/api/data/code_export": datacode_api.code_export,
    "/api/data/code_settings": datacode_api.code_settings,
    "/api/stats/normality": analysis.normality,
    "/api/stats/capability": analysis.capability,
    "/api/stats/test": analysis.hypothesis_test,
    "/api/stats/forecast": analysis.forecast,
    "/api/optimize": analysis.optimize,
    "/api/stats/t2": analysis.multivariate,
    "/api/stats/gage": analysis.gauge,
    "/api/stats/glm": analysis.glm,
    "/api/stats/alarm": analysis.explain_alarm,
    "/api/stats/chart": analysis.control_chart,
    "/api/compare": compare.compare_api,
    "/api/diagram": diagram.diagram_api,
    "/api/report/docx": report.report_docx,
    "/api/report/figure_pdf": report.figure_pdf,
    "/api/project/export": report.project_export,
    "/api/project/import": report.project_import,
    "/api/ai/config": assistant.configure,
    "/api/ai/reset": assistant.reset,
    "/api/ai/chat": assistant.chat,
    "/api/ai/stop": assistant.stop,
    "/api/ai/explain": assistant.explain,
    "/api/ai/report": assistant.ai_report,
    "/api/report/draft": draft.draft_api,
    "/api/data/samples": samples.samples_api,
    "/api/data/catalog": samples.catalog_api,
    "/api/data/load_public": samples.load_public_api,
    "/api/sweep": sweep.sweep_api,
    **causal_api.ROUTES,
    **desktop_io.ROUTES,   # 桌面版的保存 / 预览兜底（只在桌面程序启动时打开）
    **method_api.ROUTES,
    **health_api.ROUTES,
    **notebook.ROUTES,
    **library.ROUTES,
    **paper_api.ROUTES,
    **profile.ROUTES,
    **assistant.EXTRA_ROUTES,
    **ai_usage.ROUTES,      # AI 调用用量记录（token、估算花费、对 / 错标记，导出 CSV）
    **ai_delete.ROUTES,     # AI 提出的删除请求：只由网页确认框的按钮确认 / 取消（不在 AI 工具里）
    **repro_api.ROUTES,
    **knowledge_api.ROUTES,
    **refimport.ROUTES,
    **cc_api.ROUTES,
    **quality_api.ROUTES,
    **phase1_api.ROUTES,
    **roadmap.ROUTES,
    **projectx.ROUTES,
    **structures.ROUTES,
    **update_api.ROUTES,   # 软件内更新提醒（GitHub Releases）
    **startup.ROUTES,      # 网页把载入计时报回来，写进日志
    # AI 操作页面（page_drive.py）：窗口取动作、报告做完；AI 助手页的“本机 AI 程序”开关
    "/api/drive/next": page_drive.next_action,
    "/api/drive/done": page_drive.action_done,
    "/api/drive/beat": page_drive.action_beat,
    "/api/agent/enable": lambda req: _agent_enable(req),
    "/api/agent/status": lambda req: page_drive.agent_status(),
    # 本机 AI 程序（Claude Code / Codex 经 mcp_server.py）用的两个接口：只认访问令牌，见 do_POST
    "/api/agent/tools": lambda req: {"tools": page_drive.agent_tools()},
    "/api/agent/call": page_drive.agent_call,
    **realcases.ROUTES,   # 案例应用：真实数据集与一键案例分析
    **simfigs.ROUTES,   # 仿真实验的论文图数据
    **nnarch_api.ROUTES,   # 神经网络结构编辑器（方法设计）
    **ml_api.ROUTES,    # 质量控制图页的机器学习监控
    **jobs.ROUTES,      # 后台任务：偏移扫描、ARL 评价可看进度、可取消
    **interpret_api.ROUTES,   # 方法设计 → 可解释性设计
    **local_plugins.ROUTES,   # 本机统计量插件（只在本机，不进仓库）
    **ai_cache.ROUTES,        # AI 回复缓存：保留期限和一键清除
    **plugin_guard.ROUTES,    # 导入 / 重新读取插件会运行代码：先预览、须确认（覆盖上面同名的两个接口）
    **datapreview.ROUTES,   # 数据中心预览：每列概况条、临时排序 / 筛选
}
# 文献知识库提炼出的先验案例接入本地推荐（没提炼过时不起作用）
knowledge.enable_meta_prior()
GET_ROUTES: Dict[str, Callable[[], Dict[str, Any]]] = {
    "/api/presets": api.presets,
    "/api/methods": api.methods,
    "/api/data/list": api.data_list,
    "/api/ai/status": assistant.status,
    "/api/diagram/templates": diagram.templates_api,
    "/api/faults": lambda: {"faults": api.fault_catalog()},
    "/api/causal/templates": causal_api.causal_templates,
    "/api/demo/status": demo.status,   # 在线演示模式（SPC_LAB_DEMO=1）的开关和提示
    "/api/data/catalog": samples.catalog_api,   # 数据页的公开数据集目录（网页用 GET 读；POST 也照收，见 ROUTES）
    **desktop_io.GET_ROUTES,   # 桌面版：是否在桌面程序里、兜底保存到哪个文件夹
    **privacy.GET_ROUTES,      # 隐私与联网：联网的每一个地方和发送的内容
    **startup.GET_ROUTES,      # 启动时后台载入的进度
}
STATIC_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}
# 只提供这个文件夹里列出的静态文件（不接受任意路径）
STATIC_FILES = {f"/static/{f.name}": f for f in STATIC.iterdir() if f.suffix in STATIC_TYPES}


def _static_file(path: str):
    """按名字现查 static/ 里的 .js/.css（代码更新后不用重启也能拿到新文件；只认本目录里的普通文件名）。"""
    if path in STATIC_FILES:
        return STATIC_FILES[path]
    if not path.startswith("/static/"):
        return None
    name = path[len("/static/"):]
    if not name or "/" in name or "\\" in name or name.startswith("."):
        return None
    f = STATIC / name
    if f.suffix in STATIC_TYPES and f.is_file() and f.parent == STATIC:
        return f
    return None



# 页面安全策略：脚本只认本程序自己的 /static 文件，不允许内嵌脚本和 on* 事件属性（项目文件里夹带的脚本因此不会运行）；
# 样式仍允许内嵌（界面大量用 style 属性），图片只认本机、data: 和 blob:，不连别的网站，不嵌插件。
# 不能向任何地方提交表单（form-action），也不能被别的网页嵌在框里（frame-ancestors）。
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'none'")

class Handler(BaseHTTPRequestHandler):
    server_version = "SPCConsole"

    def version_string(self) -> str:   # 响应头 Server 不写 Python 版本
        return "SPCConsole"
    timeout = 60   # 连接上读写超时（秒）：半开的连接不会一直占着线程

    def log_message(self, fmt, *args):  # 安静一点：只打印错误
        pass

    # Python 自带的错误页（不支持的请求方式、请求行格式不对等）也走 _send：同样的安全响应头、JSON、中文说明
    _ERROR_TEXT = {400: "请求格式不对", 404: "没有这个页面", 405: "不支持这种请求方式", 408: "请求超时",
                   414: "网址太长", 431: "请求头太大", 501: "不支持这种请求方式", 505: "不支持这个 HTTP 版本"}

    def send_error(self, code, message=None, explain=None):   # noqa: D401 —— 覆盖 BaseHTTPRequestHandler
        self.close_connection = True
        try:
            self._send(int(code), {"error": self._ERROR_TEXT.get(int(code), "请求无法处理")})
        except OSError:
            pass

    # -------------------------------------------------------------- 安全检查
    def _allowed_hosts(self):
        port = self.server.server_address[1]
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _check(self) -> bool:
        if self.headers.get("Host") not in self._allowed_hosts():
            self._send(403, {"error": "只接受本机访问"})
            return False
        origin = self.headers.get("Origin")
        if origin and origin.replace("http://", "", 1) not in self._allowed_hosts():
            self._send(403, {"error": "拒绝跨站请求"})
            return False
        return True

    # -------------------------------------------------------------- 响应
    def _send(self, code: int, obj: Any = None, body: bytes = b"", ctype: str = "application/json",
              headers: Any = ()) -> None:
        if obj is not None:
            body = errmap.dumps(obj).encode("utf-8")   # NaN / Infinity 换成 null：浏览器的 JSON.parse 不认它们
            ctype = "application/json; charset=utf-8"
        self.send_response(code)
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-SPC-Build", BUILD_ID)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if getattr(self, "command", "") != "HEAD":
            self.wfile.write(body)

    def _reply(self, r: "auth.Reply") -> None:
        self._send(r.code, r.obj, body=r.body, ctype=r.ctype, headers=r.headers)

    def _index_html(self) -> bytes:
        return (STATIC / "index.html").read_bytes()

    def do_GET(self):
        if not self._check():
            return
        path = self.path.split("?", 1)[0]
        r = auth.route(self, "GET", path)
        if r is not None:
            return self._reply(r)
        sess, deny = auth.gate(self, "GET", path)
        if deny is not None:
            return self._reply(deny)
        with auth.request_context(sess):
            self._get(path)

    def do_HEAD(self):
        """与 GET 相同，只是不发正文（_send 里按 self.command 判断）。"""
        self.do_GET()

    def _not_allowed(self):
        if not self._check():
            return
        self._reject(405, {"error": "不支持这种请求方式（只接受 GET 和 POST）"}, extra=[("Allow", "GET, HEAD, POST")])

    do_OPTIONS = do_PUT = do_DELETE = do_PATCH = _not_allowed

    # -------------------------------------------------------------- 请求体
    def _content_length(self) -> int:
        try:
            return int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return -1

    def _reject(self, code: int, obj: Dict[str, Any], n: Optional[int] = None, extra: Any = ()) -> None:
        """不读请求体就回复（404 / 405 / 413 / 415）：先回复（带 Connection: close），再把对方已经发来的请求体读掉丢弃，最后关连接。
        直接关连接会让系统向对方发 RST，浏览器只看到“网络错误”，收不到这句中文提示。
        只丢弃 DRAIN_MAX 以内、DRAIN_SECONDS 秒内发来的部分：声明了很大的长度却不发的连接不会一直占着线程。"""
        self.close_connection = True
        self._send(code, obj, headers=[*extra, ("Connection", "close")])
        n = self._content_length() if n is None else n
        if not 0 < n <= DRAIN_MAX:
            return
        deadline = time.monotonic() + DRAIN_SECONDS
        try:
            left = n
            while left > 0:
                wait = deadline - time.monotonic()
                if wait <= 0:
                    break
                self.connection.settimeout(min(BODY_TIMEOUT, wait))
                chunk = self.rfile.read1(min(left, 1 << 20)) if hasattr(self.rfile, "read1") else self.rfile.read(min(left, 1 << 16))
                if not chunk:
                    break
                left -= len(chunk)
        except OSError:
            pass

    def _read_body(self, n: int) -> Optional[bytes]:
        """读 n 字节的请求体；对方发得比 Content-Length 少、迟迟不发完或中途断开时返回 None（不算程序错误，直接关连接）。"""
        try:
            self.connection.settimeout(BODY_TIMEOUT)
            data = self.rfile.read(n)
        except OSError:   # 超时（TimeoutError / socket.timeout）、连接被重置等
            data = b""
        finally:
            try:
                self.connection.settimeout(self.timeout)
            except OSError:
                pass
        if len(data) != n:
            self.close_connection = True
            return None
        return data

    def _too_big(self, n: int, limit: int, what: str = "这次提交的内容", how: str = "") -> None:
        """413：说清多大、上限多少、怎么办（导入数据和提交图片的办法不同，g1-14）。"""
        how = how or "请减少内容（例如少放几张图、分几次提交）后再试。"
        self._reject(413, {"error": f"{what}有 {_size_text(n)}，超过了 {_size_text(limit)} 的上限。" + how}, n)

    def _get(self, path: str) -> None:
        if path in ("/", "/index.html"):
            self._send(200, body=self._index_html(), ctype="text/html; charset=utf-8")
        elif path in GET_ROUTES:
            self._dispatch(path, GET_ROUTES[path])
        elif _static_file(path) is not None:
            f = _static_file(path)
            self._send(200, body=f.read_bytes(), ctype=STATIC_TYPES[f.suffix])
        else:
            self._send(404, {"error": "没有这个页面"})

    def _upload(self, path: str):
        """上传文件：请求体是文件原始字节（上限 25 MB），文件名放在 X-Filename 头里（URL 编码）。"""
        n = self._content_length()
        if not (self.headers.get("Content-Type") or "").startswith("application/octet-stream"):
            return self._reject(415, {"error": "上传须为文件内容"}, n)
        if n <= 0:
            self.close_connection = n < 0
            return self._send(413, {"error": "文件是空的，请重新选择文件"})
        if n > importer.MAX_UPLOAD:
            return self._too_big(n, importer.MAX_UPLOAD, "这个文件", UPLOAD_TOO_BIG_HOW)
        name = unquote(self.headers.get("X-Filename") or "")[:200]
        data = self._read_body(n)
        if data is None:
            return
        self._dispatch(path, lambda: api.data_upload(data, name))

    def do_POST(self):
        if not self._check():
            return
        path = self.path.split("?", 1)[0]
        if path in AGENT_PATHS:      # 本机 AI 程序：只认 AI 助手页开关打开后生成的令牌，不走网页的登录和 CSRF
            ok, sess = page_drive.agent_check(self)
            if not ok:
                return self._reject(401, {"error": "没有访问权限：请在控制台的“AI 助手”页打开“允许本机 AI 程序操作控制台”"},
                                    self._content_length())
            with auth.request_context(sess):
                return self._post(path)
        if path in ("/api/agent/tools", "/api/agent/call"):
            return self._reject(404, {"error": "没有这个接口"}, self._content_length())
        r = auth.route(self, "POST", path)
        if r is not None:
            return self._reply(r)
        sess, deny = auth.gate(self, "POST", path)
        if deny is not None:
            return self._reply(deny)
        with auth.request_context(sess):
            tok = page_drive.REQ_SESSION.set(sess)
            try:
                self._post(path)
            finally:
                page_drive.REQ_SESSION.reset(tok)

    def _post(self, path: str) -> None:
        if path == "/api/data/upload":
            return self._upload(path)
        fn = ROUTES.get(path)
        n = self._content_length()
        if fn is None:
            return self._reject(404, {"error": "没有这个接口"}, n)
        if not auth.is_json_type(self.headers.get("Content-Type")):
            return self._reject(415, {"error": "请求须为 JSON"}, n)
        limit = BIG_BODY.get(path, MAX_BODY)
        if n <= 0:
            self.close_connection = n < 0   # 长度写错了：不知道后面还有多少字节，回复后关掉连接
            return self._send(413, {"error": "请求内容是空的，请刷新页面后再试"})
        if n > limit:
            return self._too_big(n, limit)
        raw = self._read_body(n)
        if raw is None:   # 请求体没发完：不回复，直接关连接（不算程序错误）
            return
        try:
            req = json.loads(raw.decode("utf-8-sig"))   # 带 UTF-8 BOM 的也接受
        except (ValueError, RecursionError):   # 坏 JSON、不是 UTF-8、嵌套太深
            return self._send(400, {"error": errmap.BAD_JSON})
        if not isinstance(req, dict):
            return self._send(400, {"error": "请求内容须为 JSON 对象，请刷新页面后再试"})
        tag = page_drive.clean_tag(self.headers.get(page_drive.DRIVE_HEADER))
        self._dispatch(path, lambda: _with_ai_scope(path, req, fn, tag))

    def _dispatch(self, path: str, call: Callable[[], Any]) -> None:
        """调用接口函数并回复：输入错误 400（中文说明），程序错误 500（只给编号，详情进日志），见 errmap.classify。"""
        try:
            out = call()
        except Exception as e:
            code, obj = errmap.classify(e, path)
            return self._send(code, obj)
        try:
            body = errmap.dumps(out).encode("utf-8")
        except Exception:   # 结果里有转不成 JSON 的东西：程序错误
            return self._send(500, _internal_error(path))
        self._send(200, body=body, ctype="application/json; charset=utf-8")


def _with_ai_scope(path: str, req: Dict[str, Any], fn: Callable[[Dict[str, Any]], Any], tag: Optional[str] = None) -> Any:
    """这次请求里发出的 AI 调用，用量记录的“用途”记为接口路径，任务编号取请求里的 ai_task_id（可不带）。
    tag：AI 在页面上点运行时带的动作编号（请求头 X-SPC-AI-Drive）：记下这次结果交给 AI；后台任务在任务线程里记。"""
    tok = page_drive.TAG.set(tag)
    try:
        with ai_usage.scope(path, ai_usage.clean_task_id(req.get("ai_task_id"))):
            out = fn(req)
        if tag:
            page_drive.capture(path, req, out)
        return out
    finally:
        page_drive.TAG.reset(tok)


AGENT_PATHS = ("/api/agent/tools", "/api/agent/call")


def _agent_enable(req: Dict[str, Any]) -> Dict[str, Any]:
    """网页上的开关：打开时生成新令牌，写进 ~/.spc-lab/agent-access.json（只有本账号能读），关掉时删除。"""
    on = req.get("on") is True
    remember = req.get("remember")
    sess = page_drive.REQ_SESSION.get()
    return page_drive.agent_enable(SERVER_PORT.get("port"), sess, on, None if remember is None else bool(remember))


SERVER_PORT: Dict[str, Any] = {"port": None}


class Server(ThreadingHTTPServer):
    # 排队等待接受的连接数：默认 5 时同时来二三十个请求（例如并发的扫描、查询任务进度）会有连接被直接重置
    request_queue_size = 128
    daemon_threads = True

    def server_bind(self) -> None:
        """和标准库一样绑定端口，但不用 socket.getfqdn 反查 127.0.0.1 的主机名：
        有的 Mac 上这一步走 DNS、要等 35 秒才超时（启动时什么都不显示），还可能弹“查找本地网络设备”的系统提示。
        server_name 只是记录，控制台用不到，直接记成监听的地址。"""
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = port


def make_server(port: int = 8765, launch_token: Optional[str] = None) -> ThreadingHTTPServer:
    """launch_token：本次启动的访问令牌（见 auth.py 的“本机启动令牌”）；None 表示不检查（测试和内部调用）。"""
    httpd = Server(("127.0.0.1", port), Handler)
    httpd.daemon_threads = True
    httpd.launch_token = launch_token or None
    SERVER_PORT["port"] = httpd.server_address[1]
    # 上次开着“允许本机 AI 程序”就为这次启动换一个新令牌；没开就把可能残留的旧令牌文件删掉
    try:
        page_drive.agent_enable(SERVER_PORT["port"], None, page_drive.agent_enabled_setting())
    except Exception:   # noqa: BLE001 —— 写不了令牌文件不影响控制台本身
        pass
    # 启动时顺手删掉过期的 AI 回复缓存（后台做，不拖慢启动）
    threading.Thread(target=ai_cache.maybe_prune, daemon=True).start()
    return httpd


# ---------------------------------------------------------------------------- 本机启动令牌
def new_launch_token() -> Optional[str]:
    """启动程序用的访问令牌：SPC_LAB_NO_LAUNCH_TOKEN=1 时返回 None（不检查）；SPC_LAB_LAUNCH_TOKEN 可以指定。"""
    from .resources import _truthy
    if _truthy(os.environ.get("SPC_LAB_NO_LAUNCH_TOKEN")):
        return None
    given = (os.environ.get("SPC_LAB_LAUNCH_TOKEN") or "").strip()
    if given and all(c.isalnum() or c in "-_" for c in given) and 16 <= len(given) <= 200:
        return given
    return secrets.token_urlsafe(24)


def launch_url(url: str, token: Optional[str]) -> str:
    """带令牌的首页地址（第一次打开时用；服务器把令牌放进 Cookie 后跳回不带令牌的地址）。"""
    return f"{url}?t={token}" if token else url


def _launch_file(port: int) -> Path:
    from .resources import base_home
    return base_home() / "launch" / f"{int(port)}.token"


def save_launch_token(port: int, token: Optional[str]) -> None:
    """把令牌存在个人目录里（权限 600），让第二次双击图标时能打开已经在运行的控制台。"""
    if not token:
        return
    f = _launch_file(port)
    try:
        f.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(str(f), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(token)
    except OSError as e:
        log.warning("写不了启动令牌文件：%s", e)


def read_launch_token(port: int) -> Optional[str]:
    try:
        tok = _launch_file(port).read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return None
    return tok or None


def clear_launch_token(port: int, token: Optional[str]) -> None:
    if token and read_launch_token(port) == token:
        try:
            _launch_file(port).unlink()
        except OSError:
            pass


def serve(port: int = 8765, open_browser: bool = True) -> None:
    limit_blas_threads()   # 本进程的 numpy 已经载入，这里补上是为了让之后启动的子进程也继承（已设置的不覆盖）
    token = new_launch_token()
    httpd = make_server(port, launch_token=token)
    real_port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, name="spc-console-server", daemon=True)
    t.start()                       # 先开始应答，保存过的数据集等在后台载入（网页上显示进度）
    startup.run(background=True)
    url = launch_url(f"http://127.0.0.1:{real_port}/", token)
    save_launch_token(real_port, token)
    print(f"SPC 科研控制台已启动：{url}")
    if token:
        print("（网址里的 t=… 是本次启动的访问令牌，请不要发给别人。）")
    print("关闭此窗口或按 Ctrl+C 即可停止。")
    if open_browser:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    try:
        while t.is_alive():
            t.join(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        httpd.shutdown()
        httpd.server_close()
        clear_launch_token(real_port, token)
