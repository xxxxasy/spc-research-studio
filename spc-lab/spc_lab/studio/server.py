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
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from urllib.parse import unquote

from . import (analysis, api, assistant, auth, causal_api, cc_api, compare, demo, health_api, knowledge, knowledge_api, method_api, diagram, draft, importer, library, notebook, paper_api, phase1_api, profile, projectx, quality_api, refimport, report, repro_api,
               roadmap, samples, securestore, structures, sweep)
from . import realcases
from . import desktop_io
from . import update_api
from . import simfigs
from . import nnarch_api
from . import ml_api
from . import jobs
from . import interpret_api
from . import local_plugins
from . import plugin_guard
from . import ai_cache
from . import privacy
from . import datapreview

STATIC = Path(__file__).resolve().parent / "static"
log = logging.getLogger("spc_lab.studio.server")
INTERNAL_ERROR = "计算出错（程序内部错误，编号 {eid}）。请把这个编号和操作步骤告诉开发者；详情已写进日志。"


def _internal_error(what: str = "") -> Dict[str, Any]:
    """程序错误：完整的出错位置写进日志（带一个短编号），网页只显示通用提示和编号（不回显可能含文件路径的原始信息）。"""
    eid = secrets.token_hex(4)
    log.error("请求出错 [%s] %s", eid, what, exc_info=True)
    return {"error": INTERNAL_ERROR.format(eid=eid), "error_id": eid}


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
MAX_BODY = 64 * 1024
# 带图片的报告和项目文件可以更大（仍只在本机传输）
BIG_BODY = {"/api/report/docx": 60 * 1024 * 1024, "/api/report/figure_pdf": 20 * 1024 * 1024,
            "/api/project/import": 120 * 1024 * 1024, "/api/report/draft": 4 * 1024 * 1024,
            "/api/ai/report": 4 * 1024 * 1024, "/api/ai/chat": 1024 * 1024, **notebook.BIG_BODY, **method_api.BIG_BODY,
            **paper_api.BIG_BODY, **profile.BIG_BODY, **projectx.BIG_BODY, **repro_api.BIG_BODY, **knowledge_api.BIG_BODY, **refimport.BIG_BODY, **roadmap.BIG_BODY,
            "/api/library/save": 1024 * 1024, "/api/library/rename": 1024 * 1024, **interpret_api.BIG_BODY, **local_plugins.BIG_BODY, **plugin_guard.BIG_BODY, **desktop_io.BIG_BODY}
ROUTES: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {
    "/api/path": api.path_demo,
    "/api/arl": api.arl_study,
    "/api/data/simulate": api.data_simulate,
    "/api/data/preview": api.data_preview,
    "/api/data/delete": api.data_delete,
    "/api/data/export": api.data_export,
    "/api/data/import": api.data_import,
    "/api/data/transform": api.data_transform,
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
    **desktop_io.GET_ROUTES,   # 桌面版：是否在桌面程序里、兜底保存到哪个文件夹
    **privacy.GET_ROUTES,      # 隐私与联网：联网的每一个地方和发送的内容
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
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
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

    def _get(self, path: str) -> None:
        if path in ("/", "/index.html"):
            self._send(200, body=self._index_html(), ctype="text/html; charset=utf-8")
        elif path in GET_ROUTES:
            self._send(200, GET_ROUTES[path]())
        elif _static_file(path) is not None:
            f = _static_file(path)
            self._send(200, body=f.read_bytes(), ctype=STATIC_TYPES[f.suffix])
        else:
            self._send(404, {"error": "没有这个页面"})

    def _upload(self):
        """上传文件：请求体是文件原始字节（上限 25 MB），文件名放在 X-Filename 头里（URL 编码）。"""
        if not (self.headers.get("Content-Type") or "").startswith("application/octet-stream"):
            return self._send(415, {"error": "上传须为文件内容"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if not 0 < n <= importer.MAX_UPLOAD:
            return self._send(413, {"error": "文件为空或超过 25 MB"})
        name = unquote(self.headers.get("X-Filename") or "")[:200]
        data = self.rfile.read(n)
        try:
            self._send(200, api.data_upload(data, name))
        except ValueError as e:   # InputError 及各模块的输入错误（都是 ValueError 的子类）
            self._send(400, {"error": str(e)})
        except Exception:
            self._send(500, _internal_error(self.path))

    def do_POST(self):
        if not self._check():
            return
        path = self.path.split("?", 1)[0]
        r = auth.route(self, "POST", path)
        if r is not None:
            return self._reply(r)
        sess, deny = auth.gate(self, "POST", path)
        if deny is not None:
            return self._reply(deny)
        with auth.request_context(sess):
            self._post()

    def _post(self) -> None:
        if self.path == "/api/data/upload":
            return self._upload()
        fn = ROUTES.get(self.path)
        if fn is None:
            return self._send(404, {"error": "没有这个接口"})
        if not auth.is_json_type(self.headers.get("Content-Type")):
            return self._send(415, {"error": "请求须为 JSON"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if not 0 < n <= BIG_BODY.get(self.path, MAX_BODY):
            return self._send(413, {"error": "请求体为空或过大"})
        try:
            req = json.loads(self.rfile.read(n).decode("utf-8"))
            if not isinstance(req, dict):
                raise api.InputError("请求须为 JSON 对象")
            self._send(200, fn(req))
        except securestore.LockedError:   # 数据已加密但没有数据密钥（例如会话刚失效）
            self._send(401, {"error": "数据已加密，请先登录", "login": True})
        except ValueError as e:   # InputError、StatsError、CustomStatError、JSON 解析错误等输入问题
            f = getattr(e, "field", None)   # 出错的字段名：网页据此把报错贴到对应的输入框旁
            self._send(400, {"error": str(e), **({"field": f} if isinstance(f, str) and f else {})})
        except RuntimeError as e:  # 例如校准范围内达不到目标 ARL₀
            self._send(422, {"error": str(e)})
        except Exception:  # 程序错误：日志里记详情，网页显示通用提示和错误编号
            self._send(500, _internal_error(self.path))


def make_server(port: int = 8765, launch_token: Optional[str] = None) -> ThreadingHTTPServer:
    """launch_token：本次启动的访问令牌（见 auth.py 的“本机启动令牌”）；None 表示不检查（测试和内部调用）。"""
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.daemon_threads = True
    httpd.launch_token = launch_token or None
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
    token = new_launch_token()
    httpd = make_server(port, launch_token=token)
    real_port = httpd.server_address[1]
    added = samples.load_samples()
    url = launch_url(f"http://127.0.0.1:{real_port}/", token)
    save_launch_token(real_port, token)
    print(f"SPC 科研控制台已启动：{url}")
    if token:
        print("（网址里的 t=… 是本次启动的访问令牌，请不要发给别人。）")
    if added:
        print(f"已放入 {len(added)} 份示例数据，可在“数据”页删除。")
    print("关闭此窗口或按 Ctrl+C 即可停止。")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        clear_launch_token(real_port, token)
