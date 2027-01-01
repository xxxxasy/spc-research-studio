"""Mac 安装包验收：像用户一样装、开、用、关、再开。只在 GitHub Actions 的 macOS 机器上跑（.github/workflows/mac-install.yml）。

流程（每一步记 应有结果 / 实际结果 / 状态 通过·有问题·没测 / 截图）：
  I1 挂载 .dmg，看里面有什么，把 .app 拷到临时的“应用程序”文件夹（不碰机器自己的 /Applications）
  I2 包信息：大小、版本号、最低系统要求、签名、Gatekeeper 评估
  I3 --self-test（打包好的程序自带的自检）
  I4 包里有没有私有插件代码（statline 等）、密钥、个人数据
  L1 第一次启动（和双击一样用 open 打开；起不来再退到直接运行程序 / 只起服务）
  U1 导入 CSV、看预览（列概况和 numpy 独立算的对照）
  U2 保存到“我的数据集”（手动保存一份、自动保存一份）
  U3 画 I-MR 控制图（CL/UCL/LCL 和教科书公式独立算的对照），加入报告
  U4 导出 CSV、导出项目文件（检查文件真的生成、内容对）
  Q1 正常退出（和 Command-Q 一样发“退出”；不行再用 --stop）
  L2 再次启动
  R1 “我的数据集”里的数据还在、数和原来一样
  R2 项目文件能重新打开（先删掉数据集，再打开项目文件，数据集和报告回来）
  R3 有没保存的数据时退出，会不会提醒
  Q2 退出
  G1 模拟从网上下载（加隔离标记）后打开：Gatekeeper 的反应

浏览器部分用机器上的 Google Chrome（Playwright channel="chrome"，不下载浏览器）打开程序自己起的本机服务。
程序自己的窗口（pywebview / WebKit）不能用 Playwright 操作，只截全屏看它有没有出来。
所有临时数据放在 --out 下的 home/ 里（临时 HOME），结束时把令牌打码。
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import time
import traceback
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
BUNDLE_ID = "io.github.spc-research-studio.console"
APP_NAME = "SPC 科研控制台.app"

ap = argparse.ArgumentParser()
ap.add_argument("--dmg", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--launch", default="open", choices=["open", "exe", "server"], help="首选启动方式")
ARGS = ap.parse_args()
OUT = Path(ARGS.out).resolve()
OUT.mkdir(parents=True, exist_ok=True)
os.environ["E2E_OUT"] = str(OUT / "ui")
sys.path.insert(0, str(ROOT / "tests_e2e"))

import numpy as np  # noqa: E402

import conftest as C  # noqa: E402  界面用例的公共部分（Ui、报错收集、登录）
from data_files import make_cc_file, make_files, read_column, truth  # noqa: E402
from helpers import choose_chart, click, ds_option, fill, nav, panel, select_by_text, tab, table_rows, tr  # noqa: E402
from test_01_import import _cmp_summary, _col_summary, _dialog  # noqa: E402
from test_02_control_charts import expected_limits, read_figures  # noqa: E402
from playwright.sync_api import expect, sync_playwright  # noqa: E402

for d in (C.OUT, C.SHOTS, C.DOWNLOADS):
    d.mkdir(parents=True, exist_ok=True)
SCREEN = OUT / "screen"
SCREEN.mkdir(exist_ok=True)
LOGS = OUT / "logs"
LOGS.mkdir(exist_ok=True)
HOME = OUT / "home"            # 临时 HOME（程序的 ~/.spc-lab、~/Downloads 都在这里）
APPS = OUT / "Applications"    # 临时的“应用程序”文件夹
TOKENS: List[str] = []         # 结束时在所有文本里打码

STEPS: List[Dict[str, Any]] = []
STATE: Dict[str, Any] = {}


class Skip(Exception):
    pass


class Step:
    def __init__(self, sid: str, title: str, expected: str):
        self.d = {"id": sid, "title": title, "expected": expected, "actual": [], "status": "没测", "problems": [],
                  "shots": [], "notes": [], "duration_s": 0.0}
        STEPS.append(self.d)
        self.ui = None
        self._ui_seen = 0

    def __enter__(self):
        self.t0 = time.time()
        print(f"\n===== {self.d['id']} {self.d['title']}", flush=True)
        return self

    def act(self, text: str) -> None:
        self.d["actual"].append(str(text))
        print("  ·", text, flush=True)

    def check(self, cond: Any, what: str) -> bool:
        if not cond:
            self.d["problems"].append(what)
            print("  ✗", what, flush=True)
        return bool(cond)

    def note(self, text: str) -> None:
        self.d["notes"].append(str(text))
        print("  (注)", text, flush=True)

    def shot(self, label: str, full: bool = False) -> None:
        if self.ui is not None:
            n0 = len(self.ui.shots)
            self.ui.shot(label, full_page=full)
            self.d["shots"] += ["ui/screenshots/" + s for s in self.ui.shots[n0:]]

    def screen(self, label: str) -> Optional[str]:
        p = screen(f"{self.d['id']}-{label}")
        if p:
            self.d["shots"].append(p)
        return p

    def bind(self, ui) -> "Step":
        self.ui = ui
        self._ui_seen = len(ui.problems)
        return self

    def __exit__(self, et, ev, tb):
        self.d["duration_s"] = round(time.time() - self.t0, 1)
        if self.ui is not None:   # 这一步里浏览器控制台报错、网络 4xx/5xx
            for p in self.ui.problems[self._ui_seen:]:
                self.d["problems"].append(f"浏览器报错 [{p['kind']}] {p['text'][:400]}")
            self.d["notes"] += [n for n in self.ui.notes if n not in self.d["notes"]]
        if et is Skip:
            self.d["status"] = "没测"
            self.d["actual"].append(f"没测：{ev}")
            print("  没测：", ev, flush=True)
            return True
        if et is not None:
            self.d["status"] = "有问题"
            self.d["problems"].append(f"这一步中途出错：{et.__name__}: {str(ev)[:1500]}")
            self.d["notes"].append("".join(traceback.format_exception(et, ev, tb))[-3000:])
            if self.ui is not None:
                try:
                    self.shot("出错时", full=True)
                except Exception:   # noqa: BLE001
                    pass
            print("  出错：", et.__name__, str(ev)[:800], flush=True)
            return True
        self.d["status"] = "有问题" if self.d["problems"] else "通过"
        print("  →", self.d["status"], flush=True)
        return False


def need(key: str, what: str) -> Any:
    if not STATE.get(key):
        raise Skip(f"前面的“{what}”没成功，这一步做不了")
    return STATE[key]


def sh(cmd: List[str], timeout: float = 120, env: Optional[dict] = None, check: bool = False,
       cwd: Optional[str] = None) -> subprocess.CompletedProcess:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env, cwd=cwd)
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        r = subprocess.CompletedProcess(cmd, -9, out, f"{timeout:.0f} 秒没有结束（超时）")
    if check and r.returncode:
        raise RuntimeError(f"{' '.join(cmd)} 返回 {r.returncode}：{(r.stdout + r.stderr)[-800:]}")
    return r


_SCREEN_NO = [0]


def screen(label: str) -> Optional[str]:
    """截整个屏幕（程序自己的窗口、系统对话框都在里面）。"""
    _SCREEN_NO[0] += 1
    name = re.sub(r"[^\w\u4e00-\u9fff.-]+", "_", f"{_SCREEN_NO[0]:02d}-{label}")[:120] + ".png"
    p = SCREEN / name
    try:
        sh(["screencapture", "-x", str(p)], timeout=30)
    except Exception:   # noqa: BLE001
        return None
    return f"screen/{name}" if p.exists() and p.stat().st_size > 0 else None


def windows_of(pid: int) -> Optional[List[Dict[str, Any]]]:
    """屏幕上属于这个进程的窗口（用系统的 Quartz 接口；pywebview 带来了 pyobjc）。"""
    try:
        import Quartz
    except Exception:   # noqa: BLE001
        return None
    out = []
    for w in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID) or []:
        if int(w.get("kCGWindowOwnerPID", 0)) == pid:
            b = w.get("kCGWindowBounds") or {}
            out.append({"owner": str(w.get("kCGWindowOwnerName") or ""), "title": str(w.get("kCGWindowName") or ""),
                        "layer": int(w.get("kCGWindowLayer", 0)),
                        "w": int(b.get("Width", 0)), "h": int(b.get("Height", 0))})
    return out


def alive(pid: Optional[int]) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    r = sh(["ps", "-o", "stat=", "-p", str(pid)], timeout=10)
    return bool(r.stdout.strip()) and not r.stdout.strip().startswith("Z")


# ---------------------------------------------------------------------------- 程序
class App:
    def __init__(self, app: Path):
        self.app = app
        self.exe = app / "Contents" / "MacOS" / "spc-console"
        self.spc = HOME / ".spc-lab"
        self.proc: Optional[subprocess.Popen] = None
        self.pid = 0
        self.port = 0
        self.token = ""
        self.mode = ""
        self.ready_s = 0.0
        self.launches = 0

    def env(self) -> Dict[str, str]:
        e = {k: v for k, v in os.environ.items()
             if not (k.startswith("PYTHON") or k in ("pythonLocation", "VIRTUAL_ENV", "SPC_LAB_HOME", "E2E_OUT")
                     or k.endswith("_API_KEY"))}
        e["HOME"] = str(HOME)
        return e

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def login_url(self) -> str:
        return f"{self.base}/?t={self.token}"

    def _tokens(self) -> Dict[str, float]:
        d = self.spc / "launch"
        return {p.name: p.stat().st_mtime for p in d.glob("*.token")} if d.is_dir() else {}

    def launch(self, mode: str, timeout: float = 120) -> None:
        self.launches += 1
        before = self._tokens()
        logf = open(LOGS / f"launch-{self.launches}-{mode}.txt", "w", encoding="utf-8")
        t0 = time.time()
        self.proc = None
        if mode == "open":   # 和在访达里双击一样交给系统打开（LaunchServices），只是 HOME 换成临时目录
            r = sh(["open", "-n", "--env", f"HOME={HOME}", str(self.app)], timeout=60)
            logf.write(f"open 返回 {r.returncode}\n{r.stdout}{r.stderr}\n")
            if r.returncode:
                raise RuntimeError(f"open 返回 {r.returncode}：{(r.stdout + r.stderr).strip()[:500]}")
        elif mode == "exe":   # 直接运行程序文件（同样打开独立窗口，但不经过系统的“打开”）
            self.proc = subprocess.Popen([str(self.exe)], env=self.env(), stdout=logf, stderr=subprocess.STDOUT)
        else:                 # 只起本机服务，不开窗口
            self.proc = subprocess.Popen([str(self.exe), "--server-only", "--port", "0"], env=self.env(),
                                         stdout=logf, stderr=subprocess.STDOUT)
        diag_at = [8.0, 20.0]
        while time.time() - t0 < timeout:
            if diag_at and time.time() - t0 > diag_at[0]:
                self.diagnose(f"launch{self.launches}-{int(diag_at.pop(0))}s")
            if self.proc is not None and self.proc.poll() is not None:
                raise RuntimeError(f"程序退出了（返回码 {self.proc.returncode}）")
            now = self._tokens()
            new = [n for n, m in now.items() if n not in before or m > before[n]]
            for n in new:
                port = int(n.split(".")[0])
                tok = (self.spc / "launch" / n).read_text(encoding="utf-8").strip()
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/login.html", timeout=3)
                except Exception:   # noqa: BLE001
                    continue
                self.port, self.token, self.mode = port, tok, mode
                TOKENS.append(tok)
                self.ready_s = round(time.time() - t0, 1)
                st = {}
                try:
                    st = json.loads((self.spc / "desktop.json").read_text(encoding="utf-8"))
                except Exception:   # noqa: BLE001
                    pass
                self.pid = int(st.get("pid") or (self.proc.pid if self.proc else 0))
                return
            time.sleep(0.5)
        raise RuntimeError(f"{timeout:.0f} 秒内没有出现启动令牌 / 服务没有应答（方式 {mode}）")

    def find_pid(self) -> int:
        r = sh(["pgrep", "-f", str(self.exe)], timeout=10)
        pids = [int(x) for x in r.stdout.split() if x.strip().isdigit()]
        return pids[0] if pids else 0

    def diagnose(self, label: str) -> None:
        """启动还没好时，看程序卡在哪：Python 调用栈（py-spy）、系统调用栈（sample）、网络连接（lsof）。"""
        pid = self.proc.pid if self.proc is not None else self.find_pid()
        f = LOGS / f"diag-{label}.txt"
        parts = [f"pid {pid}，启动后 {label}"]
        if pid:
            for name, cmd in (("py-spy dump", ["sudo", "-n", shutil.which("py-spy") or "py-spy", "dump", "--pid", str(pid)]),
                              ("lsof 网络", ["lsof", "-nP", "-a", "-p", str(pid), "-i"]),
                              ("sample 1 秒", ["sample", str(pid), "1"])):
                r = sh(cmd, timeout=60)
                parts.append(f"===== {name}（返回 {r.returncode}）\n{r.stdout[-30000:]}\n{r.stderr[-3000:]}")
        f.write_text("\n".join(parts), encoding="utf-8")
        STATE.setdefault("diag", []).append(f.name)

    def log_text(self) -> str:
        p = self.spc / "desktop.log"
        return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""

    def wait_exit(self, seconds: float) -> Optional[float]:
        t0 = time.time()
        while time.time() - t0 < seconds:
            if self.proc is not None:
                if self.proc.poll() is not None:
                    return round(time.time() - t0, 1)
            elif not alive(self.pid):
                return round(time.time() - t0, 1)
            time.sleep(0.3)
        return None

    def quit_applescript(self) -> subprocess.CompletedProcess:
        return sh(["osascript", "-e", f'tell application id "{BUNDLE_ID}" to quit'], timeout=60)

    def quit_stop(self) -> subprocess.CompletedProcess:
        return sh([str(self.exe), "--stop"], timeout=60, env=self.env())

    def kill(self) -> None:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            if self.pid and alive(self.pid):
                try:
                    os.kill(self.pid, sig)
                except OSError:
                    pass
                self.wait_exit(10)


def open_ui(browser, app: "App", name: str, s: Optional[Step] = None):
    """和 conftest.open_ui 一样，只是等页面“网络安静”最多 8 秒；没安静下来就记下这段时间里一直在发的请求。"""
    ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, accept_downloads=True,
                              locale="zh-CN", timezone_id="Asia/Shanghai")
    ctx.add_init_script(C._INIT % {"en": "false"})
    ctx.set_default_timeout(20000)
    page = ctx.new_page()
    ui = C.Ui(page, ctx, Conn(app), "zh", name)
    C._attach(ui, page)
    C._update_prompt(ui)
    reqs: List[str] = []
    page.on("request", lambda r: reqs.append(f"{time.time():.1f} {r.method} {r.url.split('?')[0].replace(app.base, '')}"))
    t0 = time.time()
    page.goto(app.login_url)
    page.wait_for_url(re.compile(r"/(#.*)?$"))
    page.get_by_role("navigation").wait_for(state="visible")
    if s is not None:
        s.act(f"Chrome 打开带令牌的地址后跳回首页，左侧导航出现，用时 {time.time() - t0:.1f} 秒")
    n0 = len(reqs)
    try:
        page.wait_for_load_state("networkidle", timeout=8000)
        if s is not None:
            s.act("页面网络安静下来（networkidle）")
    except Exception:   # noqa: BLE001
        page.wait_for_timeout(6000)
        from collections import Counter
        cnt = Counter(r.split(" ", 1)[1] for r in reqs[n0:])
        msg = f"导航出现后 14 秒内页面一直有请求（Playwright 的 networkidle 等不到）：{dict(cnt.most_common(8))}"
        if s is not None:
            s.note(msg)
        (LOGS / f"requests-{name}.txt").write_text("\n".join(reqs), encoding="utf-8")
    return ui


class Conn:   # 给 conftest 的 Ui 用的“控制台”（只要 login_url）
    def __init__(self, app: App):
        self.app = app

    @property
    def login_url(self) -> str:
        return self.app.login_url


# ---------------------------------------------------------------------------- 安装
def step_fqdn_probe() -> None:
    with Step("X1", "核对启动慢的原因：反查 127.0.0.1 的主机名要多久", "记录 socket.getfqdn('127.0.0.1') 在几种情况下的用时"
              "（控制台的网页服务启动时，Python 标准库 HTTPServer.server_bind 会调用它）") as s:
        code = "import socket,time;t=time.time();n=socket.getfqdn('127.0.0.1');print(repr(n), round(time.time()-t,2))"
        for label, pre in (("普通 Python 进程", ""), ("先 import webview", "import webview;"),
                           ("先建立 Cocoa 应用（NSApplication）", "import AppKit;AppKit.NSApplication.sharedApplication();")):
            r = sh([sys.executable, "-c", pre + code], timeout=120)
            s.act(f"{label}：{(r.stdout + r.stderr).strip()[-200:]}")
        r = sh(["dscacheutil", "-q", "host", "-a", "ip_address", "127.0.0.1"], timeout=60)
        s.act("dscacheutil 反查 127.0.0.1：" + (r.stdout + r.stderr).strip().replace("\n", "；")[:300])
        hosts = Path("/etc/hosts").read_text(errors="replace")
        s.act("/etc/hosts 里 127.0.0.1 的行：" + "；".join(l for l in hosts.splitlines() if l.strip().startswith("127.0.0.1")))


def step_install() -> None:
    with Step("I1", "挂载 .dmg，把程序拷到“应用程序”", "dmg 能挂载；里面有“SPC 科研控制台.app”和指向 /Applications 的快捷方式；"
              "拷贝后的 .app 结构完整（Contents/MacOS/spc-console 可执行）") as s:
        dmg = Path(ARGS.dmg)
        s.act(f"安装包：{dmg.name}，{dmg.stat().st_size / 1e6:.1f} MB")
        src = LOGS / "dmg-source.txt"
        if src.exists():
            s.act("来源：" + src.read_text(encoding="utf-8", errors="replace").strip().replace("\n", "；"))
        mnt = OUT / "mnt"
        mnt.mkdir(exist_ok=True)
        r = sh(["hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", str(mnt), str(dmg)], timeout=180)
        if not s.check(r.returncode == 0, f"hdiutil attach 失败：{(r.stdout + r.stderr)[-500:]}"):
            return
        try:
            items = sorted(os.listdir(mnt))
            s.act(f"dmg 里的东西：{items}")
            s.check(APP_NAME in items, f"dmg 里没有 {APP_NAME}")
            links = [i for i in items if (mnt / i).is_symlink()]
            s.check(any(os.readlink(mnt / i) == "/Applications" for i in links), f"dmg 里没有指向 /Applications 的快捷方式（{links}）")
            for i in items:
                if i.lower().endswith((".txt", ".md")) and (mnt / i).is_file():
                    txt = (mnt / i).read_text(encoding="utf-8", errors="replace")
                    (LOGS / f"dmg内-{i}").write_text(txt, encoding="utf-8")
                    s.act(f"dmg 里的说明文件 {i}：{len(txt)} 字")
            APPS.mkdir(exist_ok=True)
            dst = APPS / APP_NAME
            if dst.exists():
                shutil.rmtree(dst)
            t0 = time.time()
            r = sh(["ditto", str(mnt / APP_NAME), str(dst)], timeout=600)
            s.check(r.returncode == 0, f"拷贝失败：{r.stderr[-400:]}")
            s.act(f"用 ditto 拷到临时“应用程序”文件夹，用时 {time.time() - t0:.1f} 秒（相当于拖进“应用程序”）")
            exe = dst / "Contents" / "MacOS" / "spc-console"
            if s.check(exe.exists() and os.access(exe, os.X_OK), "拷贝后的 .app 里没有可执行的 Contents/MacOS/spc-console"):
                STATE["app"] = dst
            s.note("没测：真正的拖拽安装界面（访达窗口里把图标拖到“应用程序”）——无界面机器上无法模拟鼠标拖拽；"
                   "这里用 ditto 做同样的拷贝。")
        finally:
            sh(["hdiutil", "detach", str(mnt), "-force"], timeout=120)


def step_info() -> None:
    with Step("I2", "包信息：大小、版本号、最低系统要求、签名", "Info.plist 有版本号和最低系统要求；版本号与源码 __version__ 一致；"
              "记录签名和 Gatekeeper 评估结果") as s:
        app = need("app", "安装")
        r = sh(["du", "-sk", str(app)])
        kb = int(r.stdout.split()[0])
        s.act(f".app 大小：{kb / 1024:.1f} MB（du -sk）")
        STATE["size_mb"] = round(kb / 1024, 1)
        pl = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
        keep = {k: pl.get(k) for k in ("CFBundleName", "CFBundleDisplayName", "CFBundleIdentifier", "CFBundleShortVersionString",
                                       "CFBundleVersion", "LSMinimumSystemVersion", "LSApplicationCategoryType",
                                       "NSHighResolutionCapable", "CFBundleExecutable")}
        s.act("Info.plist：" + json.dumps(keep, ensure_ascii=False))
        STATE["plist"] = keep
        src = re.search(r'^__version__\s*=\s*"([^"]+)"', (ROOT / "spc-lab" / "spc_lab" / "__init__.py").read_text(encoding="utf-8"), re.M)
        srcv = src.group(1) if src else "?"
        s.check(keep.get("CFBundleShortVersionString") == srcv, f"包里的版本号 {keep.get('CFBundleShortVersionString')} 和源码 {srcv} 不一致")
        s.check(bool(keep.get("LSMinimumSystemVersion")), "Info.plist 没写最低系统要求")
        readme = next(iter(sorted(p for p in LOGS.glob("dmg内-*") if "先读我" in p.name or "README" in p.name.upper())), None)
        if readme and keep.get("LSMinimumSystemVersion"):
            t = readme.read_text(encoding="utf-8")
            major = str(keep["LSMinimumSystemVersion"]).split(".")[0]
            s.check(f"macOS {major}" in t, f"dmg 里的说明没写和 Info.plist 一致的最低系统（macOS {major}）")
        r = sh(["file", str(app / "Contents" / "MacOS" / "spc-console")])
        s.act("程序文件：" + r.stdout.strip().split(":", 1)[-1].strip())
        r = sh(["codesign", "-dv", "--verbose=2", str(app)])
        sig = "\n".join(l for l in (r.stdout + r.stderr).splitlines() if re.match(r"(Signature|Authority|TeamIdentifier|Format|flags|Identifier)", l.strip()) or "adhoc" in l)
        s.act("codesign -dv：" + (sig.replace("\n", "；") or (r.stdout + r.stderr)[-300:]))
        r = sh(["codesign", "--verify", "--deep", "--strict", str(app)])
        s.act(f"codesign --verify --deep --strict：返回 {r.returncode} {(r.stdout + r.stderr).strip()[-300:]}")
        r = sh(["spctl", "--assess", "--type", "execute", "-vv", str(app)])
        s.act(f"Gatekeeper 评估（spctl --assess）：返回 {r.returncode}，{(r.stdout + r.stderr).strip()[-300:]}")
        STATE["spctl"] = (r.stdout + r.stderr).strip()
        s.note("没有付费签名和公证时 spctl 显示 rejected 是预期的（说明书里写了第一次要点“仍要打开”）；这里只记录。")
        (LOGS / "bundle-tree.txt").write_text(sh(["find", str(app), "-maxdepth", "4"]).stdout.replace(str(app), "<app>"), encoding="utf-8")


def step_selftest() -> None:
    with Step("I3", "程序自带的 --self-test", "返回 0；自检报告里每一项都 ok") as s:
        app = need("app", "安装")
        exe = app / "Contents" / "MacOS" / "spc-console"
        rep = LOGS / "self-test.json"
        a = App(app)
        t0 = time.time()
        r = sh([str(exe), "--self-test", "--report", str(rep)], timeout=600, env=a.env())
        s.act(f"返回 {r.returncode}，用时 {time.time() - t0:.1f} 秒")
        s.check(r.returncode == 0, f"--self-test 返回 {r.returncode}")
        if s.check(rep.exists(), "没写出自检报告"):
            d = json.loads(rep.read_text(encoding="utf-8"))
            s.act(f"frozen={d.get('frozen')} python={d.get('python')} ok={d.get('ok')}，共 {len(d.get('steps', []))} 项")
            for st in d.get("steps", []):
                s.act(("✓ " if st.get("ok") else "✗ ") + st.get("name", "") + (f"：{str(st.get('detail'))[:160]}" if st.get("detail") else ""))
                s.check(st.get("ok"), f"自检项没通过：{st.get('name')}：{str(st.get('detail'))[:300]}")
            s.check(d.get("frozen") is True, "自检报告说不是打包版（frozen 不是 true）")


def step_scan() -> None:
    with Step("I4", "包里没有私有插件代码、密钥和个人数据", "包内文件和打包进去的 Python 模块里都找不到 statline 插件（模块名、文件名）、"
              "API 密钥、~/.spc-lab 里的个人文件") as s:
        app = need("app", "安装")
        r = sh([sys.executable, str(ROOT / "tests_mac" / "scan_bundle.py"), str(app), str(LOGS)], timeout=900)
        (LOGS / "scan_bundle.txt").write_text(r.stdout + r.stderr, encoding="utf-8")
        s.check(r.returncode in (0, 1), f"扫描脚本出错（返回 {r.returncode}）：{(r.stdout + r.stderr)[-800:]}")
        try:
            res = json.loads((LOGS / "scan.json").read_text(encoding="utf-8"))
        except Exception as e:   # noqa: BLE001
            s.check(False, f"读不到扫描结果：{e}")
            return
        s.act(f"包内文件 {res['n_files']} 个；打包进去的 Python 模块 {res['n_modules']} 个；提取的标识符 {res['n_tokens']} 个")
        for k, v in res["findings"].items():
            s.act(f"{k}：{v if v else '无'}")
        for k in ("plugin_module_names", "plugin_file_names", "secret_like", "personal_files"):
            s.check(not res["findings"].get(k), f"{k} 有命中：{res['findings'].get(k)}")
        if res["findings"].get("marker_in_text"):
            s.note("“statline”出现在这些文本文件里（见上）：是控制台自己的界面函数名（例如 explainability.js 的 xplStatline，"
                   "调用本机插件的入口），不是插件代码。插件的类名、函数名另在容器里对照 tokens 文件核对。")


# ---------------------------------------------------------------------------- 界面操作
def save_via_ui(ui, do_click, label: str, timeout: float = 120) -> Path:
    """点“导出/保存”。桌面版（服务器说 desktop=true）的网页把文件交给本机服务器存进 ~/Downloads；
    普通浏览器方式是浏览器下载。两种都接住，返回生成的文件。"""
    dl_dir = HOME / "Downloads"
    st = ui.page.evaluate("() => fetch('/api/desktop/status').then(r => r.json())")
    if st.get("desktop"):
        before = {p.name for p in dl_dir.glob("*")} if dl_dir.is_dir() else set()
        do_click()
        t0 = time.time()
        while time.time() - t0 < timeout:
            new = [p for p in dl_dir.glob("*") if p.name not in before] if dl_dir.is_dir() else []
            if new:
                p = max(new, key=lambda q: q.stat().st_mtime)
                time.sleep(0.5)
                dst = C.DOWNLOADS / f"{label}--{p.name}"
                shutil.copy2(p, dst)
                ui.notes.append(f"{label}：桌面版保存兜底，存到 ~/Downloads/{p.name}")
                return dst
            time.sleep(0.3)
        raise AssertionError(f"{label}：{timeout:.0f} 秒内 ~/Downloads 里没有出现新文件")
    with ui.page.expect_download(timeout=int(timeout * 1000)) as d:
        do_click()
    dl = d.value
    dst = C.DOWNLOADS / f"{label}--{dl.suggested_filename}"
    dl.save_as(str(dst))
    ui.notes.append(f"{label}：浏览器下载 {dl.suggested_filename}")
    return dst


def notice_text(ui) -> str:
    try:
        box = ui.page.locator("#saveNotice")
        return box.inner_text(timeout=3000) if box.count() else ""
    except Exception:   # noqa: BLE001
        return ""


def import_file(s: Step, ui, path: Path, name: str, autosave: bool) -> None:
    tru = truth(path)
    nav(ui, "数据")
    tab(ui).locator("#importOpen").click()   # 数据列表是空的时，下方还有一个同名的“导入文件”（#dpEmptyImport），两个打开的是同一个导入框
    dlg = _dialog(ui)
    expect(dlg).to_be_visible()
    dlg.locator("input[type=file]").set_input_files(str(path))
    auto = dlg.get_by_label(re.compile("导入后自动保存"))
    expect(auto).to_be_visible()
    if auto.is_checked() != autosave:
        auto.set_checked(autosave)
    expect(dlg.locator("table").first).to_be_visible()
    head = table_rows(dlg.locator("table").first)[0]
    s.check(head == tru["columns"], f"{name}：原始预览表头 {head}，文件里是 {tru['columns']}")
    s.act(f"{name}：选了文件后原始预览表头 {head}")
    s.shot(f"{name}-原始预览")
    fill(dlg.get_by_label(tr(ui, "数据集名称（可不填）")), name)
    dlg.get_by_role("button", name=tr(ui, "导入为数据集")).click()
    ok = re.compile("已导入“" + re.escape(name))
    expect(dlg.get_by_text(ok)).to_be_visible(timeout=30000)
    msg = dlg.get_by_text(ok).inner_text()
    s.act(f"{name}：导入提示“{msg}”")
    nums = [int(x) for x in re.findall(r"\d+", msg.split("”")[-1])]
    s.check(nums[:3] == [tru["rows"], tru["cols"], len(tru["numeric"])],
            f"{name}：导入提示的行数/列数/数值列数 {nums[:3]}，应为 {[tru['rows'], tru['cols'], len(tru['numeric'])]}")


def step_import_and_save(ui, srcA: Path, srcB: Path) -> None:
    with Step("U1", "导入 CSV，看预览和列概况", "导入框里原始预览的表头和文件一致；导入提示的行数、列数对；"
              "列概况的有效值、缺失、均值、标准差、最小、最大和 numpy 独立算的一致") as s:
        s.bind(ui)
        import_file(s, ui, srcA, "MAC-直径", autosave=False)
        STATE["importedA"] = True
        dlg = _dialog(ui)
        expect(dlg.get_by_text(re.compile("已导入，但还没保存"))).to_be_visible()
        s.act("关掉“导入后自动保存”时提示“已导入，但还没保存”")
    with Step("U2", "保存到“我的数据集”", "点“保存到我的数据集”后提示已保存；另一份开着自动保存的导入后提示已自动保存；"
              "两份都出现在“我的数据集”里") as s:
        s.bind(ui)
        need("importedA", "导入")
        dlg = _dialog(ui)
        dlg.get_by_role("button", name=tr(ui, "保存到我的数据集")).click()
        expect(dlg.get_by_text("已保存到“我的数据集”", exact=False)).to_be_visible(timeout=15000)
        s.act("MAC-直径：点了“保存到我的数据集”，提示已保存")
        s.shot("手动保存后")
        ui.page.keyboard.press("Escape")
        expect(dlg).to_be_hidden()
        import_file(s, ui, srcB, "MAC-中文列名", autosave=True)
        dlg = _dialog(ui)
        saved = dlg.get_by_text("已自动保存到“我的数据集”", exact=False)
        s.check(saved.count() > 0 and saved.first.is_visible(), "MAC-中文列名：没看到“已自动保存到我的数据集”的提示")
        s.shot("自动保存后")
        ui.page.keyboard.press("Escape")
        expect(dlg).to_be_hidden()
        lib = tab(ui).locator("#libraryBox")
        for n in ("MAC-直径", "MAC-中文列名"):
            t0 = time.time()
            try:
                expect(lib.get_by_text(n, exact=True).first).to_be_attached(timeout=10000)
                s.act(f"“我的数据集”里出现 {n}（等了 {time.time() - t0:.1f} 秒）")
            except AssertionError:
                s.check(False, f"关掉导入框 10 秒后，数据页的“我的数据集”列表里还没有 {n}")
        s.shot("我的数据集", full=True)
        STATE["saved"] = True
        lib_dir = HOME / ".spc-lab"
        files = sorted(str(p.relative_to(lib_dir)) for p in lib_dir.rglob("*") if p.is_file() and "launch" not in p.parts)
        s.act(f"~/.spc-lab 里的文件（{len(files)} 个）：{files[:40]}")
    with Step("U1b", "列概况和 numpy 对照", "列概况每个数和 numpy 算的一致（标准差按 n−1）") as s:
        s.bind(ui)
        need("saved", "导入和保存")
        STATE["summary"] = {}
        for name, src in (("MAC-直径", srcA), ("MAC-中文列名", srcB)):
            nav(ui, "数据")
            row = tab(ui).locator("#dsList tr").filter(has_text=name).first
            row.get_by_role("button", name=tr(ui, "预览"), exact=True).click()
            head, rows = _col_summary(ui, name)
            n0 = len(ui.checks)
            _cmp_summary(ui, name, head, rows, truth(src))
            for c in ui.checks[n0:]:
                s.check(False, c)
            STATE["summary"][name] = rows
            s.act(f"{name}：列概况 {len(rows)} 列，表头 {head}")
            s.shot(f"{name}-列概况", full=True)


def step_chart(ui, srcA: Path) -> None:
    with Step("U3", "画 I-MR 控制图并加入报告", "I 图和 MR 图上标出的 CL/UCL/LCL 和教科书公式（Montgomery，d₂=1.128、D₄=3.267）"
              "独立算的一致；“＋ 加入报告”后变成“已加入报告”") as s:
        s.bind(ui)
        need("saved", "导入和保存")
        x = read_column(srcA, "直径")
        exp = expected_limits(x)["imr"]
        nav(ui, "质量控制图")
        t = tab(ui)
        cp = panel(t, "数据与控制图")
        select_by_text(cp.get_by_label("数据集", exact=True), ds_option("MAC-直径"))
        choose_chart(ui, cp, "I-MR")
        select_by_text(cp.get_by_label("数据列", exact=True), "直径")
        click(t.get_by_role("button", name="画控制图", exact=True))
        out = t.locator("#ccOut")
        expect(out.locator(".figure svg").first).to_be_visible(timeout=30000)
        figs = read_figures(out)
        s.act(f"图：{[(f['title'], f['labels']) for f in figs]}")
        s.shot("I-MR")
        if s.check(len(figs) >= 2, f"应有 I 图和 MR 图两张，结果区只有 {len(figs)} 张"):
            for j, w in enumerate(exp):
                got = figs[j]["labels"]
                half = abs(w["UCL"] - w["CL"]) or 1.0
                for lab in ("CL", "UCL", "LCL"):
                    if lab not in got:
                        if not (lab == "LCL" and w["LCL"] == 0.0):
                            s.check(False, f"第 {j + 1} 张图上没有标出 {lab}")
                        continue
                    tol = 0.003 * half + 2e-4
                    s.check(abs(got[lab] - w[lab]) <= tol, f"第 {j + 1} 张图 {lab} 显示 {got[lab]}，公式算得 {w[lab]:.5f}")
            s.act("独立算的：" + "；".join(f"{k}={v:.5f}" for w in exp for k, v in w.items()))
        add = t.get_by_role("button", name=re.compile("加入报告")).first
        expect(add).to_be_enabled()
        add.click()
        expect(t.get_by_role("button", name=re.compile("已加入报告"))).to_be_visible(timeout=10000)
        s.act("点了“＋ 加入报告”，按钮变成“已加入报告”")
        STATE["chart"] = True


def step_export(ui, srcA: Path) -> None:
    with Step("U4", "导出 CSV 和项目文件", "数据页“导出 CSV”生成的文件和原文件的数一致；“项目文件 → 保存项目”生成的 JSON 里"
              "有两份数据集和报告里的控制图") as s:
        s.bind(ui)
        need("saved", "导入和保存")
        nav(ui, "数据")
        t = tab(ui)
        row = t.locator("#dsList tr").filter(has_text="MAC-直径").first
        c = save_via_ui(ui, lambda: row.get_by_role("button", name="导出 CSV", exact=True).click(), "数据CSV")
        s.act(f"导出 CSV：{c.name}，{c.stat().st_size} 字节；页面提示：{notice_text(ui)[:200]}")
        rows = list(csv.DictReader(io.StringIO(c.read_text(encoding="utf-8-sig"))))
        s.check(len(rows) == 100, f"导出的 CSV 有 {len(rows)} 行，应为 100")
        if rows and "直径" in rows[0]:
            got = np.array([float(r["直径"]) for r in rows])
            s.check(np.allclose(got, read_column(srcA, "直径"), atol=1e-9), "导出的 CSV 里“直径”的数和原文件不一致")
        else:
            s.check(False, f"导出的 CSV 没有“直径”列：{list(rows[0]) if rows else '空'}")
        s.shot("导出CSV后")
        ui.page.get_by_role("button", name="项目文件").click()
        proj = save_via_ui(ui, lambda: ui.page.get_by_role("menuitem", name="保存项目").click(), "项目文件")
        s.act(f"保存项目：{proj.name}，{proj.stat().st_size} 字节；页面提示：{notice_text(ui)[:200]}")
        try:
            pj = json.loads(proj.read_text(encoding="utf-8"))
            names = [d.get("name") for d in pj.get("datasets", [])]
            s.act(f"项目文件里的数据集：{names}；报告条目 {len((pj.get('report') or {}).get('items', []))} 条")
            s.check("MAC-直径" in names and "MAC-中文列名" in names, f"项目文件里缺数据集：{names}")
            s.check(len((pj.get("report") or {}).get("items", [])) >= 1, "项目文件里没有报告内容")
            STATE["project"] = proj
        except json.JSONDecodeError:
            s.check(False, "项目文件不是有效的 JSON")
        s.shot("保存项目后")


def step_datacode(ui, srcA: Path) -> None:
    with Step("U5", "用代码处理数据（安装版里真的运行一段代码）", "数据页“用代码处理数据”：对 MAC-直径 写代码算 z 分数、存成新数据集，"
              "新数据集的值和 numpy 独立算的一致；页面写明在单独的受限进程里运行；想 import os 的代码被拦下") as s:
        s.bind(ui)
        need("saved", "导入和保存")
        x = read_column(srcA, "直径")
        z = (x - x.mean()) / x.std(ddof=1)
        nav(ui, "数据")
        t = tab(ui)
        box = t.locator("#dcPanel")
        box.get_by_text("打开代码框", exact=True).click()
        cb = box.locator("#dcInputs label").filter(has_text="MAC-直径").first.locator("input")
        expect(cb).to_be_visible(timeout=15000)
        cb.check()
        box.locator("#dcCode").fill("import statistics\nx = data[0]['直径']\nz = (x - x.mean()) / x.std(ddof=1)\n"
                                    "save_dataset('z分数', {'z': z})\nprint('n =', len(x), 'median =', statistics.median(list(x)))")
        t0 = time.time()
        click(box.get_by_role("button", name="运行代码", exact=True))
        res = box.locator("#dcResult")
        try:
            expect(res).to_contain_text("n =", timeout=120000)
        except AssertionError:
            if res.locator(".dc-detail pre").count():
                s.act(f"技术细节：{res.locator('.dc-detail pre').first.text_content()[-1500:]}")
            raise
        s.act(f"运行用时 {time.time() - t0:.1f} 秒；结果区：{res.inner_text()[:400]}")
        s.shot("代码运行结果")
        s.check("n = 100" in res.inner_text(), f"打印的文字应有 n = 100：{res.inner_text()[:300]}")
        s.check("单独的受限进程" in res.inner_text(), "页面应写明代码在单独的受限进程里运行")
        s.act("系统沙箱（sandbox-exec）：" + ("用上了" if "系统沙箱" in res.inner_text() else "没用上（只有程序内的限制）"))
        pv = ui.page.locator("#dsPreview")
        tbl = pv.locator(".dpx-table")
        expect(tbl).to_be_visible(timeout=20000)
        grid = table_rows(tbl)
        head = [re.sub(r"\s*[↕▲▼]\s*$", "", h) for h in grid[0]]
        if s.check("z" in head, f"新数据集里没有 z 列：{head}"):
            j = head.index("z")
            vals = [float(r[j]) for r in grid[1:]]
            s.check(len(vals) >= 10, f"预览表只有 {len(vals)} 行")
            s.check(np.allclose(vals, z[:len(vals)], atol=1e-3), f"z 分数和 numpy 算的不一致：{vals[:5]} vs {z[:5]}")
        box.locator("#dcCode").fill("import os\nprint(os.listdir('/'))")
        click(box.get_by_role("button", name="运行代码", exact=True))
        expect(box.locator("#dcResult .dc-err")).to_be_visible(timeout=60000)
        s.check("import os" in box.locator("#dcResult .dc-err").inner_text(), "import os 应被拦下并说明")
        # 代码生成的数据集存进“我的数据集”：不存的话退出时程序会弹“还有没保存的数据集”确认框（这是应有的行为），
        # 后面 Q1 发“退出”就会停在确认框上
        saved = ui.page.evaluate("""async () => {
            const l = await (await fetch('/api/data/list', { credentials: 'same-origin' })).json(); const out = [];
            for (const d of l.datasets || []) if (/z分数/.test(d.name)) {
                await post('/api/library/save', { dataset: d.id }); out.push(d.name); }
            return out; }""")
        s.act(f"把代码生成的数据集存进“我的数据集”：{saved}")
        left = ui.page.evaluate("async () => (await post('/api/library/unsaved', {})).unsaved.map(d => d.name)")
        s.act(f"还没保存的数据集：{left}")
        ui.page.wait_for_timeout(4000)   # 桌面程序每 1.5 秒查一次有没有没保存的内容，等它更新关窗确认框
        STATE["datacode"] = True


def step_datacode_child() -> None:
    with Step("I5", "安装版里代码子进程的第二道防线", "直接用安装包里的程序启动“用代码处理数据”的子进程（--datacode-child），"
              "跳过静态检查试读文件、列目录、启动命令、联网、从子类找 os.system：都被拦下；正常的 numpy 计算照常算对；"
              "套上 sandbox-exec 时照样能运行；同一份 sandbox-exec 规则下 cat 读不到主目录里的文件、curl 连不上网") as s:
        app = need("app", "安装")
        exe = app / "Contents" / "MacOS" / "spc-console"
        sys.path.insert(0, str(ROOT / "spc-lab"))
        from spc_lab.sandbox import datacode as DC
        import tempfile
        secret = Path.home() / "datacode-secret-probe.txt"
        secret.write_text("不应被读到", encoding="utf-8")
        probe = Path(tempfile.gettempdir()) / "datacode-hacked.txt"
        probe.unlink(missing_ok=True)
        cases = [("normal", "x = np.arange(10.0)\nsave_dataset('a', {'y': x * 2})\nprint(float(x.mean()))", True),
                 ("open", f"open({str(secret)!r}).read()", False),
                 ("import_os", "import os\nos.listdir('/')", False),
                 ("socket", "import socket", False),
                 ("subclass_system", "c = [x for x in ().__class__.__base__.__subclasses__() if x.__name__ == '_wrap_close'][0]\n"
                                     f"c.__init__.__globals__['system']('echo x > {probe}')", False),
                 ("np_load", f"np.load({str(secret)!r})", False)]
        for wrap in (False, True):
            for name, code, want_ok in cases:
                tmp = Path(tempfile.mkdtemp(prefix="spc-dc-"))
                (tmp / "in").mkdir()
                (tmp / "task.json").write_text(json.dumps({"code": code, "inputs": [], "limits": DC.LIMITS}), encoding="utf-8")
                cmd = [str(exe), DC.FROZEN_FLAG, str(tmp)]
                if wrap:
                    cmd = ["/usr/bin/sandbox-exec", "-p", DC._mac_profile(str(tmp), [str(app)])] + cmd
                r = sh(cmd, timeout=180, env=DC._env(), cwd=str(tmp))   # 和控制台自己启动子进程时同样的环境变量和当前目录
                out = (tmp / "out.json")
                try:
                    got = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
                except ValueError:
                    got = {}     # 文件是空的（子进程没写完就结束了）
                tag = ("sandbox-exec + " if wrap else "") + name
                s.act(f"{tag}：返回 {r.returncode}，ok={got.get('ok')}，{(got.get('errors') or [got.get('printed', '')])[:1]}"
                      + (f"；stderr：{r.stderr[-1500:]}" if not got else ""))
                if wrap and not got:   # 看系统日志里沙箱拒绝了什么，便于改规则
                    lg = sh(["/usr/bin/log", "show", "--last", "2m", "--style", "compact",
                             "--predicate", 'eventMessage CONTAINS[c] "deny"'], timeout=60)
                    deny = [x for x in (lg.stdout or "").splitlines() if "spc-console" in x or "Sandbox" in x][-6:]
                    s.act(f"{tag}：系统日志里沙箱拒绝的操作（最近几条）：{deny}")
                s.check(bool(got), f"{tag}：子进程没写出结果")
                s.check(bool(got.get("ok")) == want_ok, f"{tag}：ok 应为 {want_ok}，实际 {got.get('ok')}：{got.get('errors')}")
                if want_ok and got.get("ok"):
                    s.check(got.get("printed", "").strip() == "4.5", f"{tag}：均值应为 4.5：{got.get('printed')}")
        s.check(not probe.exists(), "子进程里的命令居然执行了（写出了探测文件）")
        # 系统沙箱的规则本身：在同样的规则下运行系统自带的 cat、curl
        tmp = Path(tempfile.mkdtemp(prefix="spc-dc-"))
        prof = DC._mac_profile(str(tmp))
        r = sh(["/usr/bin/sandbox-exec", "-p", prof, "/bin/cat", str(secret)], timeout=30)
        s.act(f"sandbox-exec 下 cat 主目录里的文件：返回 {r.returncode}，{(r.stdout + r.stderr).strip()[:200]}")
        s.check(r.returncode != 0 and "不应被读到" not in r.stdout, "sandbox-exec 的规则没挡住读主目录里的文件")
        r = sh(["/usr/bin/sandbox-exec", "-p", prof, "/usr/bin/curl", "-sS", "-m", "8", "https://example.com"], timeout=30)
        s.act(f"sandbox-exec 下 curl：返回 {r.returncode}，{(r.stdout + r.stderr).strip()[:200]}")
        s.check(r.returncode != 0, "sandbox-exec 的规则没挡住联网")
        r = sh(["/usr/bin/sandbox-exec", "-p", prof, "/bin/sh", "-c", f"echo x > {tmp}/ok.txt; read l < {tmp}/ok.txt; echo $l"], timeout=30)
        s.check(r.returncode == 0, f"sandbox-exec 下应能写临时目录：{(r.stdout + r.stderr)[-200:]}")
        secret.unlink(missing_ok=True)

def step_reopen_checks(ui) -> None:
    with Step("R1", "重启后“我的数据集”里的数据还在", "重启后“我的数据集”和数据集列表里都有 MAC-直径、MAC-中文列名；"
              "列概况的数和重启前一样") as s:
        s.bind(ui)
        need("saved", "导入和保存")
        nav(ui, "数据")
        t = tab(ui)
        for n in ("MAC-直径", "MAC-中文列名"):
            s.check(t.locator("#libraryBox").get_by_text(n, exact=True).count() > 0, f"重启后“我的数据集”里没有 {n}")
            s.check(t.locator("#dsList").get_by_text(n, exact=True).count() > 0, f"重启后数据集列表里没有 {n}（应自动放回）")
        s.shot("重启后数据页", full=True)
        for n, before in (STATE.get("summary") or {}).items():
            row = t.locator("#dsList tr").filter(has_text=n).first
            if not row.count():
                continue
            row.get_by_role("button", name=tr(ui, "预览"), exact=True).click()
            _h, rows = _col_summary(ui, n)
            s.check(rows == before, f"{n}：重启后列概况和重启前不同：前 {before}，后 {rows}")
            s.act(f"{n}：重启后列概况 {len(rows)} 列，和重启前{'一样' if rows == before else '不同'}")
    with Step("R2", "项目文件能重新打开", "删掉 MAC-直径 后“项目文件 → 打开项目”选刚才导出的文件：提示放回数据集，"
              "MAC-直径 回到数据集列表，报告页有原来加入的控制图") as s:
        s.bind(ui)
        proj = need("project", "导出项目文件")
        nav(ui, "数据")
        t = tab(ui)
        rows = t.locator("#dsList tr").filter(has_text="MAC-直径")
        for _ in range(5):
            if not rows.count():
                break
            rows.first.get_by_role("button", name="删除", exact=True).click()
            ui.page.wait_for_timeout(600)
        expect(t.locator("#dsList").get_by_text("MAC-直径", exact=True)).to_have_count(0, timeout=10000)
        s.act("在数据集列表里删掉了 MAC-直径" + (f"（弹框：{ui.dialogs[-1][:120]}）" if ui.dialogs else ""))
        # 第一次启动约 4 秒后会弹“要自动检查更新吗？”：它若正好在下拉菜单打开时弹出，点掉它的同时菜单也收起，
        # “打开项目”就点不到了。所以菜单没开就重新点开，最多试 3 次。
        item = ui.page.get_by_role("menuitem", name="打开项目")
        fcv = None
        for k in range(3):
            if not item.is_visible():
                ui.page.get_by_role("button", name="项目文件").click()
            try:
                with ui.page.expect_file_chooser(timeout=10000) as fc:
                    item.click(timeout=8000)
                fcv = fc.value
                break
            except Exception as e:   # noqa: BLE001
                s.act(f"第 {k + 1} 次点“打开项目”没打开选文件框（{type(e).__name__}），重新打开菜单再点")
        if fcv is None:
            raise AssertionError("点了 3 次“打开项目”都没有打开选文件框")
        fcv.set_files(str(proj))
        okmsg = ui.page.get_by_text(re.compile(r"已打开项目：放回 \d+ 份数据集"))
        expect(okmsg).to_be_visible(timeout=30000)
        s.act(f"提示：{okmsg.first.inner_text()[:200]}")
        nav(ui, "数据")
        expect(tab(ui).locator("#dsList").get_by_text("MAC-直径", exact=True).first).to_be_visible(timeout=15000)
        s.act("MAC-直径 回到了数据集列表")
        nav(ui, "报告与项目")
        titles = tab(ui).locator("input").evaluate_all("els => els.map(e => e.value || '')")
        s.check(any(v.startswith("质量控制图") for v in titles), f"打开项目后报告页里没有原来的控制图：{[v for v in titles if v][:5]}")
        s.shot("打开项目后报告页", full=True)


# ---------------------------------------------------------------------------- 启动 / 退出
def do_launch(s: Step, app: App, prefer: str) -> bool:
    order = {"open": ["open", "exe", "server"], "exe": ["exe", "server"], "server": ["server"]}[prefer]
    for mode in order:
        try:
            app.launch(mode)
        except Exception as e:   # noqa: BLE001
            s.check(False, f"用“{mode}”方式启动失败：{e}")
            app.kill()
            continue
        s.act(f"启动方式：{mode}（{ {'open': '和双击一样用 open 交给系统打开', 'exe': '直接运行程序文件', 'server': '只起本机服务 --server-only'}[mode] }）；"
              f"{app.ready_s} 秒后服务应答，端口 {app.port}，进程 {app.pid}")
        if mode != prefer:
            s.note(f"首选的“{prefer}”方式没起来，退到“{mode}”：和用户双击的差别见报告")
        return True
    return False


def describe_window(s: Step, app: App, label: str) -> None:
    time.sleep(4)
    w = windows_of(app.pid)
    if w is None:
        s.note("读不了屏幕窗口列表（没有 Quartz）")
    else:
        big = [x for x in w if x["layer"] == 0 and x["w"] > 300 and x["h"] > 200]
        s.act(f"屏幕上属于这个进程的窗口：{w}")
        if app.mode in ("open", "exe"):
            s.check(bool(big), "程序启动后屏幕上没有它自己的窗口（独立窗口没出来）")
    lt = app.log_text()
    for key in ("已打开独立窗口", "独立窗口打不开", "已显示控制窗口", "已在浏览器中打开"):
        if key in lt:
            s.act(f"日志里有：“{key}…”")
    if app.mode in ("open", "exe"):
        s.check("已打开独立窗口" in lt, "日志里没有“已打开独立窗口”：程序没有用独立窗口打开（可能退回了浏览器）")
    s.screen(label)


def do_quit(s: Step, app: App, applescript: bool = True) -> bool:
    lt0 = len(app.log_text())
    exited = None
    if applescript and app.mode in ("open", "exe"):
        r = app.quit_applescript()
        s.act(f"发“退出”（osascript tell application id … to quit，和 Command-Q / 程序坞“退出”同一个系统事件）：返回 {r.returncode} "
              f"{(r.stdout + r.stderr).strip()[:300]}")
        exited = app.wait_exit(30)
        if exited is None:
            s.screen("发退出30秒后")
            s.check(False, "发“退出”后 30 秒程序还在运行")
        else:
            s.act(f"{exited} 秒后进程结束")
            STATE["quit_mode"] = "applescript"
    if exited is None:
        r = app.quit_stop()
        s.act(f"用 spc-console --stop（发 SIGTERM，和说明书里的“停止后台控制台”一样）：返回 {r.returncode} {(r.stdout + r.stderr).strip()[:200]}")
        exited = app.wait_exit(30)
        if exited is None:
            s.check(False, "--stop 后 30 秒程序还在运行，只好强制结束")
            app.kill()
            return False
        s.act(f"{exited} 秒后进程结束")
        STATE.setdefault("quit_mode", "stop")
    tail = app.log_text()[lt0:]
    s.act("退出时的日志：" + " | ".join(l.split(" ", 2)[-1][:160] for l in tail.strip().splitlines()[-6:]))
    s.check("已退出" in tail, "日志里没有“---- 已退出”：程序可能没有走正常收尾（停服务、清令牌）")
    tok = app.spc / "launch" / f"{app.port}.token"
    s.check(not tok.exists(), f"退出后启动令牌文件还在（launch/{app.port}.token）")
    s.check(not (app.spc / "desktop.json").exists(), "退出后状态文件 desktop.json 还在")
    try:
        urllib.request.urlopen(app.base + "/login.html", timeout=3)
        s.check(False, "退出后端口还在应答")
    except Exception:   # noqa: BLE001
        pass
    return True


def step_unsaved_quit(ui, app: App, srcC: Path) -> None:
    with Step("R3", "有没保存的数据时退出会提醒", "导入一份不自动保存的数据后发“退出”：程序弹中文确认框、不直接退出") as s:
        s.bind(ui)
        if app.mode not in ("open", "exe"):
            raise Skip("这次是只起服务的方式，没有独立窗口，提醒框是窗口的功能")
        import_file(s, ui, srcC, "MAC-没保存", autosave=False)
        ui.page.keyboard.press("Escape")
        time.sleep(5)   # 窗口每 1.5 秒查一次有没有没保存的内容
        r = app.quit_applescript()
        s.act(f"发“退出”：返回 {r.returncode} {(r.stdout + r.stderr).strip()[:200]}")
        time.sleep(5)
        still = alive(app.pid)
        s.act("5 秒后程序" + ("还在运行（被拦下）" if still else "已经退出（没有拦）"))
        s.screen("有没保存数据时发退出")
        w = windows_of(app.pid) or []
        s.act(f"这时屏幕上属于它的窗口：{w}")
        s.check(still, "有没保存的数据集时发“退出”，程序直接退出了，没有提醒")
        if still:
            s.note("程序被拦下没退出；确认框长什么样看截图（无人值守机器上不点它，下一步用 --stop 结束）")
        STATE["unsaved_alive"] = still


def step_gatekeeper(app_path: Path) -> None:
    with Step("G1", "模拟从网上下载后第一次打开（Gatekeeper）", "加上“从网上下载”的隔离标记后打开：系统拦下并提示（没有付费签名时的预期行为）；"
              "记录提示和程序是否起来") as s:
        q = OUT / "Quarantined"
        q.mkdir(exist_ok=True)
        dst = q / APP_NAME
        sh(["ditto", str(app_path), str(dst)], timeout=600)
        stamp = "0083;%x;Safari;" % int(time.time())
        r = sh(["xattr", "-r", "-w", "com.apple.quarantine", stamp, str(dst)])
        s.act(f"加隔离标记：返回 {r.returncode}")
        r = sh(["spctl", "--assess", "--type", "execute", "-vv", str(dst)])
        s.act(f"spctl --assess：返回 {r.returncode} {(r.stdout + r.stderr).strip()[:300]}")
        home2 = OUT / "home-gk"
        home2.mkdir(exist_ok=True)
        r = sh(["open", "-n", "--env", f"HOME={home2}", str(dst)], timeout=90)
        s.act(f"open：返回 {r.returncode} {(r.stdout + r.stderr).strip()[:300]}")
        time.sleep(12)
        s.screen("隔离后打开")
        started = (home2 / ".spc-lab" / "launch").is_dir() and any((home2 / ".spc-lab" / "launch").glob("*.token"))
        s.act("程序" + ("起来了（Gatekeeper 没拦）" if started else "没有起来（被拦下或还在等用户点）"))
        s.note("真实用户看到的提示框和“系统设置 → 隐私与安全性 → 仍要打开”的流程没法在无人值守的机器上点，只截屏记录；"
               "上面截图里若有系统对话框就是 Gatekeeper 的提示。")
        if started:
            try:
                st = json.loads((home2 / ".spc-lab" / "desktop.json").read_text(encoding="utf-8"))
                os.kill(int(st["pid"]), signal.SIGTERM)
            except Exception:   # noqa: BLE001
                pass
        for p in sh(["pgrep", "-f", str(dst)]).stdout.split():
            try:
                os.kill(int(p), signal.SIGKILL)
            except OSError:
                pass


# ---------------------------------------------------------------------------- 主流程
def main() -> int:
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / "Downloads").mkdir(exist_ok=True)
    info = {"sw_vers": sh(["sw_vers"]).stdout.strip(), "arch": sh(["uname", "-m"]).stdout.strip()}
    step_fqdn_probe()
    step_install()
    step_info()
    step_selftest()
    step_scan()
    step_datacode_child()
    inputs = OUT / "inputs"
    srcA = make_cc_file(inputs)
    files = make_files(inputs / "set", seed=20261230)
    srcB = files["cjk"]
    srcC = files["normal"]
    app = App(STATE["app"]) if STATE.get("app") else None
    pw = sync_playwright().start()
    browser = None
    try:
        with Step("L1", "第一次启动", "程序起来、本机服务应答；用 open 打开时屏幕上出现程序自己的窗口，日志写“已打开独立窗口”") as s:
            if app is None:
                raise Skip("没装上")
            if do_launch(s, app, ARGS.launch):
                STATE["up1"] = True
                describe_window(s, app, "第一次启动后")
        if STATE.get("up1"):
            browser = pw.chromium.launch(channel="chrome", headless=True)
            STATE["chrome"] = browser.version
            ui = None
            with Step("U0", "用 Chrome 打开程序起的本机服务", "带启动令牌的地址能进首页，左侧导航出现") as s:
                ui = open_ui(browser, app, "mac-第一次", s)
                s.bind(ui)
                s.shot("首页")
                STATE["ui1"] = True
            if STATE.get("ui1"):
                step_import_and_save(ui, srcA, srcB)
                step_chart(ui, srcA)
                step_export(ui, srcA)
                step_datacode(ui, srcA)
            try:
                ui.ctx.close()
            except Exception:   # noqa: BLE001
                pass
        with Step("Q1", "正常退出", "发“退出”后程序在 30 秒内结束；日志写“已退出”；启动令牌和状态文件清掉；端口不再应答") as s:
            need("up1", "第一次启动")
            s.screen("退出前")
            STATE["quit1"] = do_quit(s, app)
            for p in sorted(app.spc.rglob("*")):
                if p.is_file():
                    s.act(f"退出后 ~/.spc-lab/{p.relative_to(app.spc)}（{p.stat().st_size} 字节）")
        with Step("L2", "再次启动", "同一个 HOME 再打开：程序起来，新的启动令牌") as s:
            need("app", "安装")
            if not STATE.get("up1"):
                raise Skip("第一次就没起来")
            if do_launch(s, app, ARGS.launch):
                STATE["up2"] = True
                describe_window(s, app, "再次启动后")
        if STATE.get("up2"):
            if browser is None:
                browser = pw.chromium.launch(channel="chrome", headless=True)
            ui2 = None
            with Step("U0b", "再次启动后用 Chrome 打开", "带新令牌的地址能进首页") as s:
                ui2 = open_ui(browser, app, "mac-再次", s)
                s.bind(ui2)
                STATE["ui2"] = True
            if STATE.get("ui2"):
                step_reopen_checks(ui2)
                step_unsaved_quit(ui2, app, srcC)
            try:
                ui2.ctx.close()
            except Exception:   # noqa: BLE001
                pass
            if not STATE.get("ui2"):
                for sid, t in (("R1", "重启后“我的数据集”里的数据还在"), ("R2", "项目文件能重新打开"), ("R3", "有没保存的数据时退出会提醒")):
                    with Step(sid, t, "") as s:
                        raise Skip("再次启动后 Chrome 没打开控制台")
        else:
            for sid, t in (("R1", "重启后“我的数据集”里的数据还在"), ("R2", "项目文件能重新打开"), ("R3", "有没保存的数据时退出会提醒")):
                with Step(sid, t, "") as s:
                    raise Skip("再次启动没成功")
        with Step("Q2", "第二次退出", "程序结束（若上一步弹了确认框，就用 --stop 结束）") as s:
            need("up2", "再次启动")
            if alive(app.pid):
                do_quit(s, app, applescript=not STATE.get("unsaved_alive"))
            else:
                s.act("上一步发“退出”时程序已经结束")
            app.kill()
        with Step("L3", "第三次启动：直接运行程序文件（对照启动用时）", "不经过系统“打开”、直接运行 Contents/MacOS/spc-console："
                  "记录多少秒后服务应答，和用 open 打开时比较") as s:
            need("app", "安装")
            app.launch("exe")
            s.act(f"直接运行：{app.ready_s} 秒后服务应答，端口 {app.port}，进程 {app.pid}")
            describe_window(s, app, "直接运行后")
            STATE["up3"] = True
        with Step("Q3", "用 --stop 退出（没有确认框时）", "spc-console --stop 后 30 秒内结束；日志写“已退出”；令牌和状态文件清掉") as s:
            need("up3", "第三次启动")
            r = sh(["osascript", "-e", f'tell application "System Events" to tell (first process whose unix id is {app.pid}) to click button 1 of window 1'],
                   timeout=20)
            s.act(f"先试着点窗口左上角的关闭按钮（System Events）：返回 {r.returncode} {(r.stdout + r.stderr).strip()[:200]}")
            if r.returncode == 0:
                ex = app.wait_exit(20)
                s.act("点关闭按钮后" + (f"{ex} 秒进程结束" if ex is not None else "20 秒程序还在"))
            if alive(app.pid):
                do_quit(s, app, applescript=False)
            app.kill()
        if STATE.get("app"):
            step_gatekeeper(STATE["app"])
    finally:
        if app is not None:
            app.kill()
        try:
            if browser is not None:
                browser.close()
            pw.stop()
        except Exception:   # noqa: BLE001
            pass
        finish(info)
    return 0 if all(s["status"] == "通过" for s in STEPS) else 1


def finish(info: Dict[str, Any]) -> None:
    for src in (HOME / ".spc-lab").glob("desktop.log*"):
        shutil.copy2(src, LOGS / src.name)
    tot = {k: sum(1 for s in STEPS if s["status"] == k) for k in ("通过", "有问题", "没测")}
    meta = {"run_number": os.environ.get("GITHUB_RUN_NUMBER", ""), "run_id": os.environ.get("GITHUB_RUN_ID", ""),
            "sha": os.environ.get("GITHUB_SHA", ""), "ref": os.environ.get("GITHUB_REF_NAME", ""),
            "finished": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()), "machine": info,
            "chrome": STATE.get("chrome"), "size_mb": STATE.get("size_mb"), "plist": STATE.get("plist"),
            "quit_mode": STATE.get("quit_mode"), "totals": tot}
    (OUT / "summary.json").write_text(json.dumps({"meta": meta, "steps": STEPS}, ensure_ascii=False, indent=1, default=str),
                                      encoding="utf-8")
    # 令牌打码：所有文本文件里出现的令牌、t=… 都换成 ***
    for p in OUT.rglob("*"):
        if p.is_file() and p.suffix.lower() in (".json", ".txt", ".log", ".md", ".csv") or (p.is_file() and p.name.startswith("desktop.log")):
            try:
                t = p.read_text(encoding="utf-8")
            except Exception:   # noqa: BLE001
                continue
            t2 = re.sub(r"([?&]t=)[A-Za-z0-9_-]+", r"\1***", t)
            for tok in TOKENS:
                t2 = t2.replace(tok, "***")
            if t2 != t:
                p.write_text(t2, encoding="utf-8")
    print("\n合计：", tot)
    for s in STEPS:
        print(f"{s['status']}  {s['id']} {s['title']}")
        for p in s["problems"]:
            print("      -", p[:300])


if __name__ == "__main__":
    sys.exit(main())
