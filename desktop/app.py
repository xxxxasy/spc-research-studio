"""SPC 科研控制台：桌面版启动器。

双击桌面图标（macOS 的 .app 或 Windows 快捷方式）时运行的就是这个文件：

1. 如果控制台已经在运行（上次保存的端口或默认端口 8765 能应答），直接打开它，不再启动第二份；
2. 否则在本机 127.0.0.1 上找一个空闲端口，在后台线程里启动控制台的网页服务，等它能应答；
3. 装了 pywebview 就打开一个独立的程序窗口（关掉窗口即退出）；没装就用默认浏览器打开，
   程序在后台继续运行，直到按 Ctrl+C、结束进程或运行 `app.py --stop`。

只需要 Python 3.10+ 和 numpy；pywebview 可选。日志写在 ~/.spc-lab/desktop.log。

    python3 desktop/app.py              # 正常启动
    python3 desktop/app.py --browser    # 不用独立窗口，强制用浏览器
    python3 desktop/app.py --stop       # 关掉在后台运行的控制台
    python3 desktop/app.py --server-only --port 0   # 只启动服务（调试用）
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
from typing import Any, Dict, Optional, Tuple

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

log = logging.getLogger("spc_desktop")


# ---------------------------------------------------------------------------- 目录与日志
def home_dir() -> Path:
    """控制台的个人目录（AI 助手设置、日志等），默认 ~/.spc-lab；可用环境变量 SPC_LAB_HOME 改。"""
    return Path(os.environ.get("SPC_LAB_HOME") or (Path.home() / ".spc-lab"))


def state_file() -> Path:
    return home_dir() / "desktop.json"


def setup_logging() -> Path:
    home = home_dir()
    home.mkdir(parents=True, exist_ok=True)
    path = home / "desktop.log"
    try:   # 日志超过 1 MB 就换一份，只保留上一份
        if path.exists() and path.stat().st_size > 1_000_000:
            path.replace(path.with_suffix(".log.1"))
    except OSError:
        pass
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    # 用 pythonw 或从 .app 启动时没有终端：把输出也写进日志，程序出错时有据可查
    if sys.stdout is None or sys.stderr is None:
        stream = open(path, "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or stream
        sys.stderr = sys.stderr or stream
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


def is_console(url: str, timeout: float = 0.6) -> bool:
    """这个地址上运行的是不是 SPC 科研控制台（看首页能否打开、服务名是否是 SPCConsole）。"""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status == 200 and (r.headers.get("Server") or "").startswith("SPCConsole")
    except (OSError, ValueError, urllib.error.URLError):
        return False


def find_running() -> Optional[str]:
    """已在运行的控制台地址（先看上次保存的端口，再看默认端口）；没有则返回 None。"""
    ports = []
    saved = read_state().get("port")
    if isinstance(saved, int) and 0 < saved < 65536:
        ports.append(saved)
    if DEFAULT_PORT not in ports:
        ports.append(DEFAULT_PORT)
    for p in ports:
        if is_console(url_for(p)):
            return url_for(p)
    return None


def wait_until_ready(url: str, timeout: float = 15.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if is_console(url, timeout=0.5):
            return True
        time.sleep(0.1)
    return False


def start_server(port: Optional[int] = None, load_samples: bool = True) -> Tuple[Any, threading.Thread, str]:
    """在后台线程启动控制台网页服务（只监听 127.0.0.1），返回 (服务对象, 线程, 地址)。不打开浏览器。

    port=None：依次试上次用过的端口、默认端口 8765，都被占用就用随机空闲端口（固定端口能让网页里保存的
    设置下次还在）；port=0：直接用随机空闲端口；其他数字：只用这个端口。
    """
    from spc_lab.studio import server as studio_server

    if port is None:
        candidates = []
        saved = read_state().get("port")
        if isinstance(saved, int) and 0 < saved < 65536:
            candidates.append(saved)
        candidates += [DEFAULT_PORT, 0]
    else:
        candidates = [port]
    httpd = None
    last_err: Optional[OSError] = None
    for p in dict.fromkeys(candidates):   # 去重，保持顺序
        try:
            httpd = studio_server.make_server(p)
            break
        except OSError as e:
            last_err = e
    if httpd is None:
        raise last_err or OSError("找不到可用端口")
    if load_samples:
        try:
            added = studio_server.samples.load_samples()
            if added:
                log.info("已放入 %d 份示例数据", len(added))
        except Exception as e:   # 示例数据失败不影响启动
            log.warning("示例数据没有载入：%s", e)
    url = url_for(httpd.server_address[1])
    thread = threading.Thread(target=httpd.serve_forever, name="spc-console-server", daemon=True)
    thread.start()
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


def open_window(url: str) -> bool:
    """用 pywebview 打开独立窗口，阻塞到窗口关闭。没有 pywebview 或打不开时返回 False。"""
    try:
        import webview
    except Exception:
        return False
    try:
        settings = getattr(webview, "settings", None)
        if isinstance(settings, dict):   # pywebview 5+：允许下载报告文件，外部链接用浏览器打开
            settings["ALLOW_DOWNLOADS"] = True
            settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
        webview.create_window(TITLE, url, width=WINDOW_SIZE[0], height=WINDOW_SIZE[1], min_size=MIN_SIZE)
        say("已打开独立窗口；关掉窗口即退出。")
        webview.start()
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


def open_ui(url: str, prefer_window: bool) -> str:
    """打开界面，返回实际使用的方式："window"（已关闭）或 "browser"。"""
    if prefer_window and open_window(url):
        return "window"
    open_browser(url)
    return "browser"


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


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(prog="app.py", description="SPC 科研控制台（桌面版）")
    ap.add_argument("--browser", action="store_true", help="不用独立窗口，直接用默认浏览器打开")
    ap.add_argument("--server-only", action="store_true", help="只启动服务，不打开界面（调试用）")
    ap.add_argument("--port", type=int, default=None, help="指定端口，0 表示随机空闲端口")
    ap.add_argument("--new", action="store_true", help="即使已有控制台在运行也另起一份")
    ap.add_argument("--stop", action="store_true", help="关掉在后台运行的桌面版控制台")
    # macOS 旧版本从访达启动时会多给一个 -psn_… 参数，忽略不认识的参数
    args, _unknown = ap.parse_known_args(argv)

    log_path = setup_logging()
    os.environ.setdefault("SPC_LAB_HOME", str(home_dir()))
    log.info("---- 启动（Python %s，%s）", sys.version.split()[0], sys.platform)

    if args.stop:
        return stop_running()

    problem = check_environment()
    if problem:
        alert(problem)
        return EXIT_ALERTED
    if LAB.is_dir():
        os.chdir(LAB)   # 与 启动控制台.command 一致：在 spc-lab 目录里运行
    prefer_window = not args.browser and webview_available()

    if not args.new and not args.server_only and args.port is None:
        running = find_running()
        if running:
            say(f"控制台已经在运行：{running}，直接打开。")
            open_ui(running, prefer_window)
            return 0

    try:
        httpd, thread, url = start_server(args.port)
    except OSError as e:
        alert(f"控制台没能启动：{e}\n详情见日志：{log_path}")
        return EXIT_ALERTED
    if not wait_until_ready(url):
        stop_server(httpd)
        alert(f"控制台启动后没有应答。详情见日志：{log_path}")
        return EXIT_ALERTED
    write_state(httpd.server_address[1])
    say(f"{TITLE}已启动：{url}（只在本机运行，数据不会上传）")

    stop = threading.Event()

    def _on_signal(signum, frame):   # 结束进程（--stop、Ctrl+C）时正常收尾
        stop.set()

    for sig in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
        if sig is not None:
            try:
                signal.signal(sig, _on_signal)
            except (ValueError, OSError):
                pass
    try:
        mode = "server" if args.server_only else open_ui(url, prefer_window)
        if mode != "window":   # 浏览器方式：程序留在后台，直到被要求停止
            if mode == "browser":
                say("已在浏览器中打开。程序在后台运行；按 Ctrl+C（或运行 app.py --stop）停止。")
            while not stop.wait(0.5) and thread.is_alive():
                pass
    except KeyboardInterrupt:
        pass
    finally:
        stop_server(httpd)
        clear_state()
        log.info("---- 已退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
