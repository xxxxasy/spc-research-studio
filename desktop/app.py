"""SPC 科研控制台：桌面版启动器。

双击桌面图标（macOS 的 .app 或 Windows 快捷方式）时运行的就是这个文件：

1. 如果控制台已经在运行（上次保存的端口或默认端口 8765 能应答），直接打开它，不再启动第二份；
2. 否则在本机 127.0.0.1 上找一个空闲端口，在后台线程里启动控制台的网页服务，等它能应答；
3. 装了 pywebview 就打开一个独立的程序窗口（关掉窗口即退出，后台服务一起关掉）；没装或窗口打不开时
   用默认浏览器打开，程序在后台继续运行，直到按 Ctrl+C、结束进程或运行 `app.py --stop`。

只需要 Python 3.10+ 和 numpy；pywebview 可选。日志写在 ~/.spc-lab/desktop.log。

打包成独立安装包（PyInstaller，见 BUILD.md）后，双击程序时也运行这个文件，区别是：
- 安装包自带 pywebview：界面在独立的程序窗口里打开（Mac 用系统自带的 WebKit，Windows 用系统自带的 Edge WebView2），
  关掉窗口或 Command-Q 即退出；万一窗口打不开，才改用默认浏览器，并显示一个小窗口
  “SPC 科研控制台正在运行 [在浏览器中打开] [退出]”（需要 tkinter）；
- 启动时读取配置文件 ~/.spc-lab/config.json（端口、是否自动打开浏览器、数据文件夹、语言、AI 默认设置），
  没有时自动写一份默认的。

    python3 desktop/app.py              # 正常启动
    python3 desktop/app.py --browser    # 不用独立窗口，强制用浏览器
    python3 desktop/app.py --stop       # 关掉在后台运行的控制台
    python3 desktop/app.py --server-only --port 0   # 只启动服务（调试用）
    python3 desktop/app.py --self-test --report 结果.json   # 自检：算一张控制图，再启动服务、访问几个接口后退出
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

TITLE = "SPC 科研控制台"
DEFAULT_PORT = 8765          # 与 spc-lab/启动控制台.command 相同，方便两种方式互相认出对方
WINDOW_SIZE = (1360, 880)
MIN_SIZE = (960, 640)
EXIT_ALERTED = 10            # 已经弹窗告诉用户原因的退出码（外层启动脚本不再重复弹窗）

FROZEN = bool(getattr(sys, "frozen", False))   # 用 PyInstaller 打包后为 True
DESKTOP_DIR = Path(__file__).resolve().parent
REPO = DESKTOP_DIR.parent
LAB = REPO / "spc-lab"
if not FROZEN and LAB.is_dir() and str(LAB) not in sys.path:
    sys.path.insert(0, str(LAB))

# 线性代数库的线程数缺省为 1（须在导入 numpy 之前；用户自己设置过的不动）。多线程的网页服务里，
# OpenBLAS 等按核数各开一组线程会互相争抢，几百阶矩阵的特征值能慢几十倍。见 spc_lab/blas_env.py。
try:
    from spc_lab.blas_env import limit_blas_threads
    limit_blas_threads()
except Exception:   # 控制台模块缺失时后面会给出说明，这里不影响启动
    pass

log = logging.getLogger("spc_desktop")
T0 = time.monotonic()   # 程序开始运行（本文件被载入）的时刻：日志里“启动计时”各步都从这里算起


def mark(what: str) -> None:
    """日志里记一步启动用时（desktop.log 里“启动计时”开头的行），排查“打开很慢”用。"""
    log.info("启动计时 %s：启动后 %.2f 秒", what, time.monotonic() - T0)


# ---------------------------------------------------------------------------- 配置文件
def load_config() -> Dict[str, Any]:
    """读 ~/.spc-lab/config.json（没有就写一份默认的）；控制台模块导入失败时用内置默认值。"""
    try:
        from spc_lab.studio import resources
        return resources.load_config(create=True)
    except Exception as e:   # 环境不完整时 check_environment 会给出清楚的提示
        return {"port": DEFAULT_PORT, "open_browser": True, "data_dir": "", "language": "zh", "ai": {},
                "_problem": f"读不了配置（{type(e).__name__}: {e}），先用默认设置"}


def apply_config(cfg: Dict[str, Any]) -> None:
    try:
        from spc_lab.studio import resources
        resources.apply_config(cfg)
        papers = resources.knowledge_papers_dir()
        if FROZEN and papers.is_dir():   # 安装包：内置知识卡在程序自己的资源文件夹里
            os.environ.setdefault("SPC_LAB_KNOWLEDGE", str(papers))
    except Exception:
        pass


# ---------------------------------------------------------------------------- 目录与日志
def home_dir() -> Path:
    """控制台的个人目录（AI 助手设置、日志等），默认 ~/.spc-lab；可用环境变量 SPC_LAB_HOME 改。"""
    return Path(os.environ.get("SPC_LAB_HOME") or (Path.home() / ".spc-lab"))


def state_file() -> Path:
    return home_dir() / "desktop.json"


class _LogStream:
    """没有终端时代替 sys.stdout / sys.stderr：按行写进日志（日志文件轮换时不会写到已关闭的文件上）。"""

    def __init__(self, level: int) -> None:
        self.level, self.buf, self.busy = level, "", False

    def write(self, text: str) -> int:
        if self.busy:   # 日志本身出错时 logging 会往 stderr 写，避免递归
            return len(text)
        self.busy = True
        try:
            self.buf += text
            while "\n" in self.buf:
                line, self.buf = self.buf.split("\n", 1)
                if line.strip():
                    log.log(self.level, line.rstrip())
        finally:
            self.busy = False
        return len(text)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False


def setup_logging() -> Path:
    from logging.handlers import RotatingFileHandler
    home = home_dir()
    home.mkdir(parents=True, exist_ok=True)
    path = home / "desktop.log"
    # 日志超过 2 MB 就换一份，保留 3 份旧的（desktop.log.1 … .3），运行很久也不会无限变大
    handler = RotatingFileHandler(path, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    lab = logging.getLogger("spc_lab")   # 引擎和控制台各模块的诊断信息（spc_lab/log.py）也写进同一个日志
    lab.addHandler(handler)
    lab.setLevel(logging.INFO)
    # 用 pythonw 或从 .app 启动时没有终端：把输出也写进日志，程序出错时有据可查
    if sys.stdout is None or sys.stderr is None:
        sys.stdout = sys.stdout or _LogStream(logging.INFO)
        sys.stderr = sys.stderr or _LogStream(logging.ERROR)
    return path


def say(msg: str) -> None:
    """同时打印到终端（如果有）和写日志。"""
    log.info(msg)
    if sys.stdout is not None and getattr(sys.stdout, "isatty", lambda: False)():
        print(msg, flush=True)


def alert(msg: str) -> None:
    """没有终端时，用系统对话框告诉用户出了什么问题。"""
    say(msg)
    if sys.stdin is not None and getattr(sys.stdin, "isatty", lambda: False)():
        return   # 在终端里运行，打印出来就够了
    try:
        if sys.platform == "darwin":
            script = ('on run argv\n display dialog (item 1 of argv) with title "SPC 科研控制台" '
                      'buttons {"好"} default button 1 with icon caution\nend run')
            subprocess.run(["/usr/bin/osascript", "-e", script, msg], timeout=600,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, msg, TITLE, 0x30)
    except Exception:   # 弹不出对话框也不要紧，日志里有
        pass


# ---------------------------------------------------------------------------- 状态文件
def read_state() -> Dict[str, Any]:
    try:
        data = json.loads(state_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(port: int) -> None:
    try:
        state_file().write_text(json.dumps({"port": port, "pid": os.getpid(), "started": time.time()}),
                                encoding="utf-8")
    except OSError as e:
        log.warning("写不了状态文件：%s", e)


def clear_state() -> None:
    if read_state().get("pid") == os.getpid():
        try:
            state_file().unlink()
        except OSError:
            pass


# ---------------------------------------------------------------------------- 服务
def url_for(port: int) -> str:
    return f"http://127.0.0.1:{port}/"


# 访问本机控制台（127.0.0.1）不走系统代理：设了代理的电脑上，代理那边认不出本机地址，或要先绕一圈才失败
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _local_open(req: Any, timeout: float) -> Any:
    return _LOCAL.open(req, timeout=timeout)


def console_build(url: str, timeout: float = 0.6) -> Optional[str]:
    """这个地址上运行的是 SPC 科研控制台时返回它的网页版本指纹（旧版本没有指纹时返回 ""）；不是控制台返回 None。"""
    try:
        with _local_open(url, timeout=timeout) as r:
            if r.status == 200 and (r.headers.get("Server") or "").startswith("SPCConsole"):
                return r.headers.get("X-SPC-Build") or ""
    except (OSError, ValueError, urllib.error.URLError):
        pass
    return None


def is_console(url: str, timeout: float = 0.6) -> bool:
    """这个地址上运行的是不是 SPC 科研控制台（看首页能否打开、服务名是否是 SPCConsole）。"""
    return console_build(url, timeout) is not None


def own_build() -> Optional[str]:
    try:
        from spc_lab.studio import server as studio_server
        return studio_server.BUILD_ID
    except Exception:
        return None


def find_running(preferred: Optional[int] = None) -> Optional[str]:
    """已在运行的控制台地址（先看上次保存的端口，再看配置的端口和默认端口）；没有则返回 None。"""
    ports = []
    saved = read_state().get("port")
    if isinstance(saved, int) and 0 < saved < 65536:
        ports.append(saved)
    for p in (preferred, DEFAULT_PORT):
        if isinstance(p, int) and 0 < p < 65536 and p not in ports:
            ports.append(p)
    mine = own_build()
    for p in ports:
        build = console_build(url_for(p))
        if build is None:
            continue
        if mine and build != mine:   # 后台开着的是另一个版本（例如更新前没关掉的旧版）：不用它，另起一份新版
            log.info("端口 %d 上运行的是另一个版本（%s，本程序 %s），不复用", p, build or "旧版", mine)
            continue
        return _with_launch_token(url_for(p), p)
    return None


def _with_launch_token(url: str, port: int) -> str:
    """已在运行的控制台：带上它启动时存下的访问令牌（见 spc_lab/studio/auth.py 的“本机启动令牌”）。"""
    try:
        from spc_lab.studio import server as studio_server
        return studio_server.launch_url(url, studio_server.read_launch_token(port))
    except Exception:
        return url


def wait_until_ready(url: str, timeout: float = 15.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if is_console(url, timeout=0.5):
            return True
        time.sleep(0.1)
    return False


def start_server(port: Optional[int] = None, load_samples: bool = True,
                 preferred: Optional[int] = None, launch_token: Optional[str] = None, background: bool = True) -> Tuple[Any, threading.Thread, str]:
    """在后台线程启动控制台网页服务（只监听 127.0.0.1），返回 (服务对象, 线程, 地址)。不打开浏览器。

    port=None：依次试上次用过的端口、配置文件里的端口（preferred）、默认端口 8765，都被占用就用随机空闲端口
    （固定端口能让网页里保存的设置下次还在；配置为 0 表示每次随机）；port=0：直接用随机空闲端口；
    其他数字：只用这个端口。
    """
    from spc_lab.studio import server as studio_server

    if port is None:
        candidates: List[int] = []
        saved = read_state().get("port")
        if preferred == 0:
            candidates = [0]
        else:
            if isinstance(saved, int) and 0 < saved < 65536:
                candidates.append(saved)
            if isinstance(preferred, int) and 0 < preferred < 65536:
                candidates.append(preferred)
            candidates += [DEFAULT_PORT, 0]
    else:
        candidates = [port]
    httpd = None
    last_err: Optional[OSError] = None
    for p in dict.fromkeys(candidates):   # 去重，保持顺序
        try:
            httpd = studio_server.make_server(p, launch_token=launch_token)
            break
        except OSError as e:
            last_err = e
    if httpd is None:
        raise last_err or OSError("找不到可用端口")
    mark("端口就绪")
    url = url_for(httpd.server_address[1])
    thread = threading.Thread(target=httpd.serve_forever, name="spc-console-server", daemon=True)
    thread.start()
    if load_samples:
        # 保存过的数据集、自定义统计量、本机插件：服务先开始应答、窗口先出来，这些在后台载入
        # （网页上显示“正在载入你保存的数据集”，载完自动刷新；某一项出错不影响启动）。以前在这里等它们全部载完，
        # 数据多时窗口要好几秒才出来。background=False（自检）时等载完再返回。
        try:
            from spc_lab.studio import startup
            startup.run(background=background)
        except Exception as e:   # 载入出错不影响启动
            log.warning("保存的数据没有载入：%s", e)
    return httpd, thread, url


def stop_server(httpd: Any) -> None:
    try:
        httpd.shutdown()
        httpd.server_close()
    except Exception as e:
        log.warning("关闭服务时出错：%s", e)


# ---------------------------------------------------------------------------- 窗口
def webview_available() -> bool:
    try:
        import webview  # noqa: F401
        return True
    except Exception:
        return False


def _origin(url: Any) -> str:
    """网址的 “协议://主机:端口” 部分（小写）；读不出来时返回空字符串。"""
    from urllib.parse import urlsplit
    try:
        u = urlsplit(str(url or ""))
        if u.scheme not in ("http", "https") or not u.hostname:
            return ""
        return f"{u.scheme}://{u.hostname.lower()}:{u.port or (443 if u.scheme == 'https' else 80)}"
    except ValueError:
        return ""


class WindowApi:
    """给独立窗口里的网页用的几个本机功能（网页里通过 window.pywebview.api 调用）。

    网页在普通浏览器里下载文件、打开打印页靠浏览器自己；在独立窗口里由这里接手：
    - save_file：弹出系统的“存储为”对话框，把网页生成的文件（报告、CSV、图片、项目文件）存到你选的位置；
    - open_in_browser：把一份 HTML（例如要打印成 PDF 的报告）存进预览文件夹，用默认浏览器打开。

    安全：每个方法先核对窗口当前显示的是本机控制台的页面（127.0.0.1 / localhost 加本次端口），
    不是就拒绝——万一窗口被带到别的网站，那个网站也用不了这些功能。open_in_browser 只写 .html 预览页，
    页面里加不运行脚本的安全策略（见 spc_lab/studio/desktop_io.py）。
    """

    def __init__(self, base_url: str = "") -> None:
        # 下划线开头：pywebview 只把公开的属性和方法交给网页。窗口对象若是公开属性，
        # pywebview 会试着把它也整个交给网页，可能导致这座“桥”接不上（网页里就没有 save_file）。
        self._window: Any = None
        self._origins = set()
        o = _origin(base_url)
        if o:
            port = o.rsplit(":", 1)[1]
            self._origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    def _trusted(self) -> bool:
        """窗口当前页面是不是本机控制台自己的页面。读不到地址时也当作不是（网页会改用本机服务器保存）。"""
        if not self._origins or self._window is None:
            return False
        try:
            cur = self._window.get_current_url()
        except Exception:
            return False
        return _origin(cur) in self._origins

    def save_file(self, filename: str, data_b64: str) -> Dict[str, Any]:
        import base64
        if not self._trusted():
            log.warning("拒绝了不是控制台页面发来的保存请求")
            return {"ok": False, "error": "只有控制台自己的页面能保存文件"}
        name = Path(str(filename or "download")).name or "download"
        try:
            from spc_lab.studio import desktop_io
            name = desktop_io.safe_name(name)
        except Exception as e:      # 扩展名不允许等：交回网页说明
            return {"ok": False, "error": str(e)}
        try:
            import webview
            dialog = getattr(getattr(webview, "FileDialog", None), "SAVE", None)
            if dialog is None:
                dialog = webview.SAVE_DIALOG
            picked = self._window.create_file_dialog(dialog, directory=str(Path.home() / "Downloads"),
                                                    save_filename=name)
        except Exception as e:
            log.exception("存储对话框打不开")
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}
        if not picked:
            return {"ok": False, "cancelled": True}
        target = Path(picked[0] if isinstance(picked, (list, tuple)) else picked)
        try:
            target.write_bytes(base64.b64decode(data_b64 or ""))
        except Exception as e:
            log.exception("文件没存成")
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}
        say(f"已保存：{target}")
        return {"ok": True, "path": str(target)}

    def open_in_browser(self, html: str, filename: str = "report.html") -> Dict[str, Any]:
        if not self._trusted():
            log.warning("拒绝了不是控制台页面发来的打开请求")
            return {"ok": False, "error": "只有控制台自己的页面能打开预览"}
        try:
            from spc_lab.studio import desktop_io
            f = desktop_io.write_preview(html, filename)
            return {"ok": bool(desktop_io.open_local(f))}
        except Exception as e:
            log.exception("打印页没打开")
            return {"ok": False, "error": str(e) if type(e).__name__ == "DesktopIOError" else f"{type(e).__name__}: {e}"}


def guard_navigation(window: Any, home_url: str, origins: set) -> Callable[..., None]:
    """窗口只许显示本机控制台的页面：发现被带到别的网址（例如点了文件里夹带的链接）就回到控制台，
    并把那个网址（只限 http/https）交给系统浏览器打开。返回事件处理函数（测试里直接调用）。"""
    def check(*_a: Any) -> None:
        try:
            cur = window.get_current_url()
        except Exception:
            return
        if not cur or str(cur).startswith("about:blank") or _origin(cur) in origins:
            return
        log.warning("窗口被带到了控制台以外的地址，已回到控制台")
        try:
            window.load_url(home_url)
        except Exception:
            log.exception("回不到控制台页面")
        try:
            from spc_lab.studio import desktop_io
            desktop_io.open_external(cur)
        except Exception:
            pass
    return check


class CloseGuard:
    """关窗口前提醒“还有没保存的内容”（数据集没存进“我的数据集”、论文初稿改了没存）。

    pywebview 关窗口时在界面线程里看 window.confirm_close：为真就用 window.localization 里的文字弹系统确认框，
    用户点“取消”就不关。这里在后台每隔一两秒查一次有没有没保存的内容，据此打开或关掉 confirm_close、
    把确认框的文字换成具体内容。不在关闭事件里现查，免得在界面线程里等网页或服务器（有的平台会卡死）。"""

    def __init__(self, window: Any, check: Optional[Any] = None, interval: float = 1.5) -> None:
        self.win = window
        self.interval = interval
        if check is None:
            from spc_lab.studio.desktop_io import close_check
            check = close_check
        self.check = check
        self.items: list = []

    def texts(self, items: list) -> Dict[str, str]:
        from spc_lab.studio.desktop_io import close_message
        return {"global.quitConfirmation": close_message(items) if items else "确定要关闭吗？",
                "global.quit": "仍然关闭", "global.cancel": "取消"}

    def refresh(self) -> list:
        try:
            items = list(self.check() or [])
        except Exception:      # 查不到就不拦着（不能让用户关不掉窗口）
            log.exception("查没保存的内容时出错")
            items = []
        self.items = items
        texts = self.texts(items)
        try:
            self.win.confirm_close = bool(items)
        except Exception:
            pass
        for loc in self._localizations():
            try:
                loc.update(texts)
            except Exception:
                pass
        return items

    def _localizations(self) -> list:
        out = []
        loc = getattr(self.win, "localization", None)
        if isinstance(loc, dict):
            out.append(loc)
        try:   # 有的版本关窗口时读全局的那份
            import webview.localization as wl
            g = getattr(wl, "original_localization", None)
            if isinstance(g, dict) and all(g is not x for x in out):
                out.append(g)
        except Exception:
            pass
        return out

    def run(self, stop: threading.Event) -> None:
        while not stop.wait(self.interval):
            self.refresh()

    def start(self) -> threading.Event:
        stop = threading.Event()
        self.refresh()
        threading.Thread(target=self.run, args=(stop,), name="spc-close-guard", daemon=True).start()
        return stop


def open_window(url: str, stop: Optional[threading.Event] = None) -> bool:
    """用 pywebview 打开独立窗口，阻塞到窗口关闭（或 stop 被设置）。没有 pywebview 或打不开时返回 False。"""
    try:
        import webview
    except Exception as e:
        log.info("没有 pywebview（%s），改用浏览器", e)
        return False
    api = WindowApi(url)
    os.environ["SPC_LAB_DESKTOP"] = "1"   # 本机服务器的保存 / 预览兜底（见 spc_lab/studio/desktop_io.py）
    try:
        settings = getattr(webview, "settings", None)
        if isinstance(settings, dict):   # pywebview 5+：允许下载，外部链接（数据来源、密钥申请页等）用浏览器打开
            settings["ALLOW_DOWNLOADS"] = True
            settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
        window = webview.create_window(TITLE, url, width=WINDOW_SIZE[0], height=WINDOW_SIZE[1], min_size=MIN_SIZE,
                                       js_api=api, confirm_close=False, text_select=True)
        api._window = window
        guard = CloseGuard(window)       # 有没保存的数据时关窗口先弹中文确认框
        guard_stop = guard.start()
        try:   # 页面载入时核对地址：不是本机控制台就回来（pywebview 5+ 有这些事件；没有也不影响打开）
            nav = guard_navigation(window, url, set(api._origins))
            ev = getattr(window, "events", None)
            # 只挂在 loaded 上（pywebview 在另一个线程里调用它）。不能挂在 before_load 上：pywebview 在界面主线程里
            # 同步调用 before_load 的处理函数，而 nav 里的 get_current_url 要等 loaded 事件，loaded 又要等这个处理函数返回，
            # 结果每次打开页面主线程都卡住，直到 pywebview 的 20 秒等待超时，这 20 多秒里窗口一直是空白的。
            e = getattr(ev, "loaded", None)
            if e is not None:
                e += nav
            seen = set()
            for name, what in (("shown", "窗口出现"), ("loaded", "窗口里的网页载入完成")):
                e = getattr(ev, name, None)
                if e is not None:
                    def once(*_a, _n=name, _w=what):
                        if _n not in seen:
                            seen.add(_n)
                            mark(_w)
                    e += once
        except Exception as e:
            log.warning("没能装上窗口地址检查：%s", e)
        if stop is not None:   # --stop 或系统要求退出时，把窗口关掉（不再问：用户已经要求退出）
            def watch():
                stop.wait()
                guard_stop.set()
                try:
                    window.confirm_close = False
                except Exception:
                    pass
                try:
                    window.destroy()
                except Exception:
                    pass
            threading.Thread(target=watch, name="spc-window-stop", daemon=True).start()
        storage = home_dir() / "window-storage"   # 网页里保存的设置（语言、各页参数）下次打开还在
        storage.mkdir(parents=True, exist_ok=True)
        say("已打开独立窗口；关掉窗口即退出。")
        mark("开始建窗口")
        try:
            webview.start(private_mode=False, storage_path=str(storage), localization=guard.texts(guard.items))
        finally:
            guard_stop.set()
        return True
    except Exception as e:
        log.exception("独立窗口打不开，改用浏览器：%s", e)
        return False


def open_browser(url: str) -> None:
    try:
        ok = webbrowser.open(url)
    except Exception:
        ok = False
    if not ok:
        alert(f"没能自动打开浏览器，请手动在浏览器里打开：{url}")


def open_ui(url: str, prefer_window: bool, stop: Optional[threading.Event] = None) -> str:
    """打开界面，返回实际使用的方式："window"（已关闭）或 "browser"。"""
    if prefer_window and open_window(url, stop):
        return "window"
    open_browser(url)
    return "browser"


# ---------------------------------------------------------------------------- 打包版的小控制窗口
WINDOW_TEXT = {
    "zh": {"running": "SPC 科研控制台正在运行", "open": "在浏览器中打开", "quit": "退出",
           "note": "控制台只在这台电脑上运行，数据不会上传。\n点“退出”或关掉这个小窗口就会关闭控制台；\n"
                   "退出前请先在页面里导出项目或存进数据集库。"},
    "en": {"running": "SPC Research Console is running", "open": "Open in browser", "quit": "Quit",
           "note": "The console runs only on this computer; nothing is uploaded.\nQuit (or closing this window) "
                   "stops the console;\nexport your project in the page first."},
}


def run_control_window(url: str, stop: threading.Event, lang: str = "zh") -> bool:
    """显示“正在运行 [在浏览器中打开] [退出]”小窗口，阻塞到用户退出或 stop 被设置。没有 tkinter 或没有图形界面时返回 False。

    macOS：程序留在程序坞；点程序坞图标重新打开页面，程序坞菜单或 Command-Q 的“退出”关闭控制台。
    """
    try:
        import tkinter as tk
    except Exception:
        return False
    try:
        root = tk.Tk()
    except Exception as e:   # 没有图形界面（例如远程终端）
        log.info("控制窗口打不开：%s", e)
        return False
    t = WINDOW_TEXT.get(lang, WINDOW_TEXT["zh"])

    def quit_app(*_):
        stop.set()
        try:
            root.destroy()
        except Exception:
            pass

    def reopen(*_):
        try:
            root.deiconify()
            root.lift()
        except Exception:
            pass
        open_browser(url)

    root.title(TITLE)
    root.resizable(False, False)
    frame = tk.Frame(root, padx=18, pady=14)
    frame.pack()
    tk.Label(frame, text=t["running"], font=("", 14, "bold")).pack(anchor="w")
    tk.Label(frame, text=url.split("?", 1)[0], fg="#2f6b4f").pack(anchor="w", pady=(2, 8))
    tk.Label(frame, text=t["note"], justify="left", fg="#555").pack(anchor="w")
    row = tk.Frame(frame, pady=10)
    row.pack(fill="x")
    tk.Button(row, text=t["open"], command=reopen, default="active").pack(side="left")
    tk.Button(row, text=t["quit"], command=quit_app).pack(side="right")
    root.protocol("WM_DELETE_WINDOW", quit_app)
    root.bind("<Return>", reopen)
    if sys.platform == "darwin":
        try:   # 程序坞：点图标 = 重新打开页面；“退出” = 关闭控制台
            root.createcommand("tk::mac::ReopenApplication", reopen)
            root.createcommand("tk::mac::Quit", quit_app)
        except Exception:
            pass

    def poll():
        if stop.is_set():
            quit_app()
        else:
            root.after(400, poll)

    root.after(400, poll)
    say("已显示控制窗口；点“退出”或关掉小窗口即关闭控制台。")
    try:
        root.mainloop()
    except KeyboardInterrupt:
        pass
    stop.set()
    # 在创建 Tk 的这个线程里把窗口对象回收掉。否则它们可能在别的线程（例如网页服务的线程）里被垃圾回收，
    # Tcl 会报“async handler deleted by the wrong thread”并让整个程序崩溃（Windows 上是 0x80000003）。
    del frame, row, root
    import gc
    gc.collect()
    return True


# ---------------------------------------------------------------------------- 自检（打包后在 CI 里运行）
def _get_json(url: str) -> Any:
    with _local_open(url, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def save_bridge_check(url: str, step: Any) -> bool:
    """“保存桥”自检：窗口里网页保存文件有两条路——
    1. window.pywebview.api.save_file（WindowApi 必须把 save_file 交给网页，窗口对象不能是公开属性，否则桥接不上）；
    2. 桥没接上时由本机服务器存进“下载”文件夹（/api/desktop/save）。
    两条都核对：WindowApi 的公开成员、网页脚本里两条路都在、兜底保存真的写出了内容一致的文件。"""
    import base64
    ok = True
    api = WindowApi()
    public = [n for n in dir(api) if not n.startswith("_")]
    ok &= step("保存桥：窗口接口只公开 save_file / open_in_browser",
               callable(getattr(api, "save_file", None)) and set(public) == {"save_file", "open_in_browser"}, ", ".join(public))
    with _local_open(url + "static/common.js", timeout=10) as r:
        js = r.read().decode("utf-8", "replace")
    ok &= step("保存桥：网页脚本先用 pywebview.api.save_file、再用 /api/desktop/save",
               "pywebview.api.save_file" in js and "/api/desktop/save" in js)
    st = _get_json(url + "api/desktop/status")
    ok &= step("保存兜底已打开（/api/desktop/status）", bool(st.get("desktop")), str(st.get("downloads") or ""))
    body = "SPC 控制台自检：保存桥\n".encode("utf-8")
    req = urllib.request.Request(url + "api/desktop/save", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"filename": "自检.txt", "data_b64": base64.b64encode(body).decode()}).encode())
    try:
        with _local_open(req, timeout=10) as r:
            res = json.loads(r.read().decode("utf-8"))
        p = Path(res.get("path") or "")
        good = bool(res.get("ok")) and p.is_file() and p.read_bytes() == body
        detail = str(p)
    except Exception as e:
        good, detail = False, f"{type(e).__name__}: {e}"
    ok &= step("保存兜底：写进下载文件夹的文件内容一致", good, detail)
    return bool(ok)


def datacode_check(step: Callable[..., bool]) -> None:
    """“用代码处理数据”在这个程序里真的能运行：起单独的子进程跑一小段代码，再试一段想开命令的代码（应被拦下）。"""
    try:
        import numpy as np
        from spc_lab.sandbox import datacode as DC
        inp = [("自检", {"x": np.arange(10.0), "t": [str(i) for i in range(10)]})]
        r = DC.run("y = data[0]['x'] * 2\nsave_dataset('自检结果', {'y': y})\nprint(float(y.mean()))", inp)
        iso = r.get("isolation") or {}
        ok = bool(r.get("ok")) and r.get("printed", "").strip() == "9.0" and len(r.get("outputs") or []) == 1
        if sys.platform == "darwin":   # Mac 上必须套上系统沙箱
            ok = ok and iso.get("os_sandbox") is True
        step("用代码处理数据：子进程里运行一段代码", ok,
             f"用时 {r.get('seconds')} 秒；系统沙箱：{iso.get('os_sandbox')}；" + "；".join(r.get("errors") or [])
             + (f"；{r.get('detail')}" if r.get("detail") else ""))
        bad = ("c = [x for x in ().__class__.__base__.__subclasses__() if x.__name__ == '_wrap_close'][0]\n"
               "c.__init__.__globals__['system']('echo x')")
        r2 = DC.run(bad, inp, _skip_check=True)
        step("用代码处理数据：想开命令的代码被子进程拦下", r2.get("ok") is False and any("不能做这件事" in e for e in r2.get("errors") or []),
             "；".join(r2.get("errors") or [])[:300] + (f"；{r2.get('detail')}" if r2.get("detail") else ""))
    except Exception as e:   # noqa: BLE001
        step("用代码处理数据：子进程里运行一段代码", False, f"{type(e).__name__}: {e}")


def self_test(report: Optional[str] = None) -> int:
    """不打开浏览器：算一张控制图和一份报告草稿，再启动网页服务、访问首页和几个接口，然后退出。

    结果写进 report（JSON）和日志；全部通过返回 0。打包好的程序没有终端输出，CI 靠 report 文件判断。
    """
    import io
    import contextlib
    import tempfile

    out: Dict[str, Any] = {"ok": False, "frozen": FROZEN, "python": sys.version.split()[0], "platform": sys.platform,
                           "steps": []}

    def step(name: str, ok: bool, detail: Any = "") -> bool:
        out["steps"].append({"name": name, "ok": bool(ok), "detail": detail})
        say(("✓ " if ok else "✗ ") + name + (f"：{detail}" if detail else ""))
        return ok

    tmp = tempfile.TemporaryDirectory(prefix="spc-selftest-")
    old_env = {k: os.environ.get(k) for k in ("SPC_LAB_HOME", "SPC_LAB_DESKTOP", "SPC_LAB_DOWNLOADS")}
    os.environ["SPC_LAB_HOME"] = tmp.name   # 自检不碰你自己的数据
    os.environ["SPC_LAB_DESKTOP"] = "1"     # 和桌面窗口一样打开保存兜底，下面核对“保存桥”
    os.environ["SPC_LAB_DOWNLOADS"] = str(Path(tmp.name) / "downloads")
    httpd = None
    try:
        problem = check_environment()
        if not step("环境（Python、numpy、控制台程序）", problem is None, problem or ""):
            return 1
        from spc_lab.studio import resources
        from spc_lab.studio.__main__ import self_check
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = self_check()
        if not step("计算自检（控制图、过程能力、报告草稿）", code == 0, buf.getvalue().strip()[-600:]):
            return 1
        data = resources.sample_data_dir()
        step("示例数据文件夹", data.is_dir(), str(data))
        papers = resources.knowledge_papers_dir()
        step("内置知识卡文件夹", papers.is_dir(), str(papers))
        if FROZEN:   # 安装包必须带着独立窗口组件，否则会退回浏览器
            import importlib
            plat = {"darwin": "webview.platforms.cocoa", "win32": "webview.platforms.winforms"}.get(sys.platform)
            try:
                importlib.import_module("webview")
                if plat:
                    importlib.import_module(plat)
                step("独立窗口组件（pywebview）", True, plat or "")
            except Exception as e:
                step("独立窗口组件（pywebview）", False, f"{type(e).__name__}: {e}")
        httpd, thread, url = start_server(port=0, load_samples=True, background=False)
        if not step("网页服务启动", wait_until_ready(url, timeout=20), url):
            return 1
        presets = _get_json(url + "api/presets")
        step("接口 /api/presets", bool(presets.get("presets")), f"{len(presets.get('presets') or [])} 个预设")
        lst = _get_json(url + "api/data/list")
        step("接口 /api/data/list", isinstance(lst.get("datasets"), list), f"{len(lst.get('datasets') or [])} 份数据")   # 第一次打开是空的
        from spc_lab.studio import samples
        samples.load_examples(only=[n for n in samples.AUTO_NAMES if "轴径" in n])
        step("载入一份示例数据", any("轴径" in d.get("name", "") for d in _get_json(url + "api/data/list").get("datasets") or []))
        with _local_open(url + "static/common.js", timeout=10) as r:
            step("网页文件 /static/common.js", r.status == 200 and len(r.read()) > 1000)
        with _local_open(url, timeout=10) as r:
            step("首页", r.status == 200 and b"<html" in r.read().lower())
        save_bridge_check(url, step)
        datacode_check(step)
        out["ok"] = all(s["ok"] for s in out["steps"])
        return 0 if out["ok"] else 1
    except Exception as e:
        log.exception("自检出错")
        step("自检出错", False, f"{type(e).__name__}: {e}")
        return 1
    finally:
        if httpd is not None:
            stop_server(httpd)
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        tmp.cleanup()
        if report:
            try:
                Path(report).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
            except OSError as e:
                log.warning("写不了自检结果：%s", e)


# ---------------------------------------------------------------------------- 停止
def stop_running() -> int:
    st = read_state()
    pid, port = st.get("pid"), st.get("port")
    if not isinstance(pid, int) or not isinstance(port, int) or not is_console(url_for(port)):
        say("没有找到在后台运行的桌面版控制台。")
        return 0
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError as e:
        say(f"没能结束进程 {pid}：{e}")
        return 1
    say(f"已让控制台（端口 {port}）退出。")
    return 0


# ---------------------------------------------------------------------------- 收尾（各种退出方式都走这里）
class Shutdown:
    """收尾只做一次：删本次的启动令牌和状态文件、关网页服务、日志写“---- 已退出”。

    正常关窗口、--stop（SIGTERM）、Command-Q / 程序坞“退出”（Mac 上由系统直接结束进程，main 里的 finally 来不及运行）
    都调用 run()；第二次调用等第一次做完就返回。先删文件（快），再关服务（最多等几秒）。"""

    def __init__(self, httpd: Any, token: Optional[str]) -> None:
        self.httpd, self.token = httpd, token
        self._lock = threading.Lock()
        self.done = threading.Event()

    def run(self, note: str = "") -> None:
        with self._lock:
            if self.done.is_set():
                return
            try:
                port = self.httpd.server_address[1]
                try:
                    from spc_lab.studio import server as studio_server
                    studio_server.clear_launch_token(port, self.token)
                except Exception as e:
                    log.warning("删启动令牌时出错：%s", e)
                clear_state()
                t = threading.Thread(target=stop_server, args=(self.httpd,), name="spc-stop-server", daemon=True)
                t.start()
                t.join(3.0)   # 关服务最多等 3 秒（正在回答的请求不等）
                log.info("---- 已退出%s", note)
                for h in log.handlers:
                    try:
                        h.flush()
                    except Exception:
                        pass
            finally:
                self.done.set()


STOP_SIGNALS = tuple(s for s in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGHUP", None)) if s is not None)
_KEEP: List[Any] = []
STOP_GRACE = 3.0   # 收到 --stop 后，等窗口自己关掉的最长秒数；超过就收尾后直接结束进程


def watch_stop_signals(stop: threading.Event, shutdown: Callable[..., None], done: Optional[threading.Event] = None,
                       grace: float = STOP_GRACE, exit_fn: Optional[Callable[[int], None]] = None) -> Callable[[], None]:
    """--stop（SIGTERM）和关掉终端（SIGHUP）时退出，几秒内一定结束。返回撤销用的函数。

    Python 的信号处理函数只在主线程回到 Python 代码时才运行。独立窗口开着时主线程一直在系统的界面循环里，
    信号要等十几秒（Mac 安装包测试 Q3：16 秒）；“还有没保存的内容”确认框开着时更是一直等用户点，--stop 关不掉（Q2）。
    所以用 signal.set_wakeup_fd 让信号一到就写进一个本地 socket，另开一个线程读它：先通知窗口关闭（stop），
    grace 秒内正常收尾（done）没做完，就自己收尾（shutdown）后直接结束进程。必须在主线程里调用；Windows 上只设普通的处理函数。"""
    exit_fn = exit_fn or os._exit

    def _on_signal(signum, frame):
        stop.set()

    old = {}
    for sig in STOP_SIGNALS:
        try:
            old[sig] = signal.signal(sig, _on_signal)
        except (ValueError, OSError):
            pass
    if os.name != "posix" or not old:
        def undo_plain() -> None:
            for sig, h in old.items():
                try:
                    signal.signal(sig, h)
                except (ValueError, OSError, TypeError):
                    pass
        return undo_plain
    import socket
    r, w = socket.socketpair()
    w.setblocking(False)
    _KEEP.append((r, w))   # 留住两端：socket 对象被回收就会关掉，信号写不进来
    try:
        old_fd = signal.set_wakeup_fd(w.fileno(), warn_on_full_buffer=False)
    except (ValueError, OSError) as e:
        log.warning("没能装上结束信号的监听：%s", e)
        r.close()
        w.close()
        old_fd = None
    wanted = {int(s) for s in STOP_SIGNALS}
    undone = threading.Event()

    def reader() -> None:
        try:
            while True:
                data = r.recv(64)
                if not data or undone.is_set():
                    return
                if wanted & set(data):
                    break
        except OSError:
            return
        stop.set()
        log.info("收到结束请求，正在退出")
        if done is not None:
            if done.wait(grace):
                return   # 窗口按时关掉了，main 已正常收尾
        else:
            time.sleep(grace)
        if undone.is_set():
            return
        try:
            shutdown("（窗口没有及时关闭，直接结束）")
        except Exception:
            log.exception("收尾时出错")
        logging.shutdown()
        exit_fn(0)

    if old_fd is not None:
        threading.Thread(target=reader, name="spc-stop-signal", daemon=True).start()

    def undo() -> None:
        undone.set()
        if old_fd is not None:
            try:
                signal.set_wakeup_fd(old_fd)
            except (ValueError, OSError):
                pass
            try:
                w.send(b"\0")
            except OSError:
                pass
        for sig, h in old.items():
            try:
                signal.signal(sig, h)
            except (ValueError, OSError, TypeError):
                pass
    return undo


_TERM_CALLBACKS: List[Callable[[], None]] = []
_TERM_OBSERVER: List[Any] = []


def on_app_terminate(callback: Callable[[], None]) -> bool:
    """macOS：程序要被结束时（Command-Q、程序坞“退出”、注销 / 关机）先调用 callback。

    独立窗口（pywebview 的 Cocoa 部分）收到“退出”后由系统直接 exit()，main 里的 finally 和 atexit 都不运行，
    启动令牌和状态文件会留在磁盘上（Mac 安装包测试 Q1）。系统在 exit() 之前会发 NSApplicationWillTerminateNotification，
    在这个通知里收尾。不是 Mac、或没有 pyobjc 时返回 False。"""
    _TERM_CALLBACKS.append(callback)
    if _TERM_OBSERVER:
        return True
    if sys.platform != "darwin":
        return False
    try:
        import AppKit
        import Foundation
    except Exception as e:
        log.info("没有 pyobjc（%s），系统退出时的收尾靠窗口关闭事件", e)
        return False

    def fire() -> None:
        for fn in list(_TERM_CALLBACKS):
            try:
                fn()
            except Exception:
                log.exception("退出收尾出错")

    try:
        cls = _observer_class(Foundation, fire)
        obs = cls.alloc().init()
        Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            obs, b"spcAppWillTerminate:", AppKit.NSApplicationWillTerminateNotification, None)
        _TERM_OBSERVER.append(obs)   # 留住对象，不被回收
        return True
    except Exception as e:
        log.warning("没能注册系统退出时的收尾：%s", e)
        return False


def _observer_class(Foundation: Any, fire: Callable[[], None]) -> Any:
    class SPCConsoleTerminateObserver(Foundation.NSObject):
        def spcAppWillTerminate_(self, note):
            fire()
    return SPCConsoleTerminateObserver


# ---------------------------------------------------------------------------- 入口
def check_environment() -> Optional[str]:
    if sys.version_info < (3, 10):
        return (f"当前的 Python 是 {sys.version.split()[0]}，控制台需要 3.10 或更新的版本。"
                "请先双击运行仓库里的“安装 SPC 科研控制台.command”。")
    try:
        import numpy  # noqa: F401
    except ImportError:
        return "这个 Python 里没有 numpy。请先双击运行仓库里的“安装 SPC 科研控制台.command”，再打开本程序。"
    try:
        import spc_lab.studio.server  # noqa: F401
    except Exception as e:
        return f"找不到控制台程序（{type(e).__name__}: {e}）。如果挪动过仓库文件夹，请重新制作桌面图标。"
    return None


def codestat_child(argv: list) -> Optional[int]:
    """安装包里没有单独的 Python：试运行“代码”写法的统计量时，控制台用程序自己带 --codestat-child 再启动一份，
    这一份只做试运行（读写临时目录里的 task.json / out.json），不开窗口、不起服务、不写日志。"""
    if not argv or argv[0] != "--codestat-child":
        return None
    from spc_lab.sandbox import codestat
    return codestat.child_main(argv[1:])


def datacode_child(argv: list) -> Optional[int]:
    """“用代码处理数据”的子进程（安装包里同样用程序自己再启动一份）：只运行那段代码（读写临时目录里的文件），
    不开窗口、不起服务、不写日志。限制见 spc_lab/sandbox/datacode.py。"""
    if not argv or argv[0] != "--datacode-child":
        return None
    from spc_lab.sandbox import datacode_child
    return datacode_child.main(argv[1:])


def main(argv: Optional[list] = None) -> int:
    args0 = list(sys.argv[1:] if argv is None else argv)
    if args0[:1] == ["--mcp"]:
        # 本机工具接口（Claude Code、Codex 等用自己的登录调用控制台）：只走标准输入输出，不开窗口、不起服务、不写日志到屏幕
        from spc_lab.studio import mcp_server
        return mcp_server.main()
    child = codestat_child(args0)
    if child is not None:
        return child
    child = datacode_child(args0)
    if child is not None:
        return child
    ap = argparse.ArgumentParser(prog="app.py", description="SPC 科研控制台（桌面版）")
    ap.add_argument("--browser", action="store_true", help="不用独立窗口，直接用默认浏览器打开")
    ap.add_argument("--server-only", action="store_true", help="只启动服务，不打开界面（调试用）")
    ap.add_argument("--port", type=int, default=None, help="指定端口，0 表示随机空闲端口")
    ap.add_argument("--new", action="store_true", help="即使已有控制台在运行也另起一份")
    ap.add_argument("--stop", action="store_true", help="关掉在后台运行的桌面版控制台")
    ap.add_argument("--control-window", action="store_true",
                    help="用浏览器打开，并显示“正在运行 / 退出”小窗口（打包版默认如此）")
    ap.add_argument("--self-test", "--check", dest="self_test", action="store_true",
                    help="自检后退出（不打开浏览器）")
    ap.add_argument("--report", help="自检结果写到这个 JSON 文件")
    # macOS 旧版本从访达启动时会多给一个 -psn_… 参数，忽略不认识的参数
    args, _unknown = ap.parse_known_args(argv)

    cfg = load_config()
    apply_config(cfg)   # data_dir → SPC_LAB_HOME（要在写日志之前）
    log_path = setup_logging()
    os.environ.setdefault("SPC_LAB_HOME", str(home_dir()))
    log.info("---- 启动（Python %s，%s，%s）", sys.version.split()[0], sys.platform, "安装包" if FROZEN else "源码")
    if cfg.get("_problem"):
        log.warning(cfg["_problem"])

    if args.stop:
        return stop_running()
    if args.self_test:
        return self_test(args.report)

    problem = check_environment()
    if problem:
        alert(problem)
        return EXIT_ALERTED
    if LAB.is_dir() and not FROZEN:
        os.chdir(LAB)   # 与 启动控制台.command 一致：在 spc-lab 目录里运行
    try:
        from spc_lab.studio import resources
        if resources.apply_ai_defaults(cfg):
            log.info("已按配置文件设置 AI 服务的默认值（不含密钥）")
    except Exception as e:
        log.warning("配置文件里的 AI 设置没有生效：%s", e)
    # 打包版默认用独立窗口；--browser 或窗口打不开时，改用浏览器 +“正在运行 / 退出”小窗口
    prefer_window = not args.browser and not args.control_window and not args.server_only and webview_available()
    use_control = (FROZEN or args.control_window) and not args.server_only
    if prefer_window:
        os.environ["SPC_LAB_DESKTOP"] = "1"   # 服务器启动前就打开桌面版的保存 / 预览兜底
    want_browser = bool(cfg.get("open_browser", True))
    lang = cfg.get("language") or "zh"

    mark("读完配置、写好日志")
    if not args.new and not args.server_only and args.port is None:
        running = find_running(cfg.get("port"))
        mark("查过有没有已在运行的控制台")
        if running:
            say(f"控制台已经在运行：{running}，直接打开。")
            open_ui(running, prefer_window)
            return 0

    from spc_lab.studio import server as studio_server
    mark("载入程序模块")
    token = studio_server.new_launch_token()   # 本次启动的访问令牌（SPC_LAB_NO_LAUNCH_TOKEN=1 时不用）
    try:
        httpd, thread, url = start_server(args.port, preferred=cfg.get("port"), launch_token=token)
    except OSError as e:
        alert(f"控制台没能启动：{e}\n详情见日志：{log_path}")
        return EXIT_ALERTED
    if not wait_until_ready(url):
        stop_server(httpd)
        alert(f"控制台启动后没有应答。详情见日志：{log_path}")
        return EXIT_ALERTED
    mark("本机服务开始应答")
    # 先装好结束信号的处理，再写状态文件：写完状态、还没装好处理时收到 --stop，进程会直接被结束，留下过期的状态文件
    stop = threading.Event()
    shutdown = Shutdown(httpd, token)
    watch_stop_signals(stop, shutdown.run, shutdown.done)   # --stop、关掉终端：几秒内一定结束（窗口关不掉时也是）
    write_state(httpd.server_address[1])
    studio_server.save_launch_token(httpd.server_address[1], token)
    if shutdown.done.is_set():   # 写的同时已经收尾过了：把刚写的再清掉
        clear_state()
        studio_server.clear_launch_token(httpd.server_address[1], token)
    say(f"{TITLE}已启动：{url}（只在本机运行，数据不会上传）")
    url = studio_server.launch_url(url, token)   # 打开界面用带令牌的地址（日志里不记令牌）

    if prefer_window:
        on_app_terminate(shutdown.run)       # Mac 上 Command-Q / 程序坞“退出”：系统结束进程前收尾
    try:
        mode = ""
        if prefer_window:
            if open_window(url, stop):
                mode = "window"   # 窗口已关闭 = 退出
            else:
                say("独立窗口打不开，改用浏览器。")
        if mode == "window":
            pass
        elif use_control:
            if want_browser:
                open_browser(url)
            if run_control_window(url, stop, lang):
                mode = "window"   # 小窗口已关闭 = 退出
            else:
                mode = "browser"
                if not want_browser:
                    say(f"请在浏览器里打开：{url}")
        else:
            mode = "server" if args.server_only else open_ui(url, False)
        if mode != "window":   # 浏览器方式：程序留在后台，直到被要求停止
            if mode == "browser":
                say("已在浏览器中打开。程序在后台运行；按 Ctrl+C（或运行 app.py --stop）停止。")
            while not stop.wait(0.5) and thread.is_alive():
                pass
    except KeyboardInterrupt:
        pass
    finally:
        shutdown.run()
    return 0


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()   # 打包版：偏移扫描等多图并行计算用 spawn 子进程，子进程从这里进入后直接去干活
    code = main()
    if FROZEN:   # 打包版：窗口关掉后立刻结束整个程序（不等可能还在算的后台线程）
        logging.shutdown()
        os._exit(code)
    sys.exit(code)
