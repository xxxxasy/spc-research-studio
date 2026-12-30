"""真实浏览器验收测试的公共夹具（pytest + Playwright 同步 API）。

- 每次测试会话启动一个真实的控制台服务：自己的端口、自己的临时 SPC_LAB_HOME，用启动令牌（/?t=…）登录，
  和用户双击启动程序走同一条路（python -m spc_lab.studio）。
- 每个用例一个新的浏览器上下文（Cookie、localStorage 都是新的），收集：浏览器控制台 error / warning、
  页面未捕获的异常、网络 4xx / 5xx。任何一条（不在 ALLOWED 例外表里）都让用例失败。
- 每个用例结束截图（用例名.png），中途关键步骤也可以 shot()。
- 会话结束写 summary.json：每个用例的名字、状态（通过 / 有问题 / 没测）、耗时、错误、浏览器报错、截图名、软检查失败项。

环境变量：
  E2E_OUT       结果目录（默认 tests_e2e/_out）
  E2E_CHANNEL   浏览器通道（默认 chrome，即机器上装的 Google Chrome；不下载浏览器）
  E2E_HEADED=1  有界面运行（本机调试用）
  E2E_SLOWMO    每步之间停多少毫秒（调试用）
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPC_LAB = ROOT / "spc-lab"
OUT = Path(os.environ.get("E2E_OUT") or (Path(__file__).parent / "_out")).resolve()
SHOTS = OUT / "screenshots"
DOWNLOADS = OUT / "downloads"

# ---------------------------------------------------------------------------- 允许的浏览器报错（必须写原因）
# 每条：(类型, 正则, 原因)。类型：console-error / console-warning / pageerror / http
ALLOWED: List[tuple] = [
    # 浏览器自己请求网站图标，控制台没有 favicon.ico 时是 404，与软件功能无关
    ("http", r"/favicon\.ico$", "浏览器自动请求网站图标"),
    ("console-error", r"favicon\.ico", "浏览器自动请求网站图标（同上，控制台里的那条）"),
    # 页面一直在等“AI 要在页面上做的事”（/api/drive/next）：用例故意重启控制台时，这个等待请求连不上属正常（页面会自己重试）
    ("http", r"请求失败 POST \S+/api/drive/(next|beat) net::ERR_", "控制台重启时，等待 AI 页面动作的请求断开（页面自己重试）"),
    ("console-error", r"Failed to load resource: net::ERR_\w+ @ \S+/api/drive/(next|beat)", "同上，控制台里的那条"),
    # 设密码、登录时会换会话：这时正在发的等待请求带的是旧令牌，被拒一次后页面自动取新令牌重试
    ("http", r"403 POST \S+/api/drive/(next|beat) \{\"error\": \"页面已过期，请刷新后再试\", \"csrf\": true\}", "换会话那一刻的等待请求被拒一次（自动重试）"),
    ("console-error", r"status of 403 \(Forbidden\) @ \S+/api/drive/(next|beat)", "同上，控制台里的那条"),
]


def _allowed(kind: str, text: str) -> bool:
    return any(k == kind and re.search(rx, text or "") for k, rx, _ in ALLOWED)


# ---------------------------------------------------------------------------- 控制台服务
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Console:
    """一个真实运行的控制台进程。restart() 用同一个 SPC_LAB_HOME 重新启动（检查“下次打开还在”）。"""

    def __init__(self, home: Path, log: Path):
        self.home = home
        self.log_path = log
        self.proc = None
        self.port = 0
        self.token = ""
        self.starts = 0

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def login_url(self) -> str:
        return f"{self.base}/?t={self.token}"

    def start(self) -> None:
        self.port = _free_port()
        env = dict(os.environ)
        env.update({"SPC_LAB_HOME": str(self.home), "PYTHONUTF8": "1", "OMP_NUM_THREADS": "1",
                    "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"})
        for k in ("SPC_LAB_NO_LAUNCH_TOKEN", "SPC_LAB_LAUNCH_TOKEN", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY"):
            env.pop(k, None)   # 走真实的启动令牌；不带任何付费模型的密钥
        self.starts += 1
        fh = open(self.log_path, "a", encoding="utf-8")
        fh.write(f"\n===== 启动第 {self.starts} 次，端口 {self.port} =====\n")
        fh.flush()
        self.proc = subprocess.Popen([sys.executable, "-m", "spc_lab.studio", "--port", str(self.port), "--no-browser"],
                                     cwd=str(SPC_LAB), env=env, stdout=fh, stderr=subprocess.STDOUT)
        tok_file = self.home / "launch" / f"{self.port}.token"
        end = time.time() + 90
        while time.time() < end:
            if self.proc.poll() is not None:
                raise RuntimeError(f"控制台进程退出了（返回码 {self.proc.returncode}），见 {self.log_path}")
            if tok_file.exists() and tok_file.read_text(encoding="utf-8").strip():
                self.token = tok_file.read_text(encoding="utf-8").strip()
                try:
                    urllib.request.urlopen(self.base + "/login.html", timeout=3)
                    return
                except Exception:   # noqa: BLE001 —— 还没开始监听
                    pass
            time.sleep(0.3)
        raise RuntimeError("控制台 90 秒内没有启动")

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)
        self.proc = None

    def restart(self) -> None:
        self.stop()
        self.start()


def load_samples(c: Console) -> None:
    """第一次打开时数据列表是空的，而多数用例假定示例已经在列表里：像用户点“载入示例数据”一样，走公开接口载入全部示例。
    列表里已经有示例时什么都不做（个别用例会把示例全部移除，下一个用例开始前由 ui 夹具补回来）。"""
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
    op.open(c.login_url, timeout=30).read()      # 用启动令牌换会话 Cookie
    csrf = json.loads(op.open(c.base + "/api/auth/csrf", timeout=30).read()).get("csrf") or ""
    have = json.loads(op.open(c.base + "/api/data/list", timeout=30).read()).get("datasets", [])
    if any(str(d.get("name", "")).startswith("示例（模拟）") for d in have):
        return
    req = urllib.request.Request(c.base + "/api/data/samples", data=b"{}", method="POST",
                                 headers={"Content-Type": "application/json", "X-CSRF-Token": csrf, "Origin": c.base})
    op.open(req, timeout=120).read()


@pytest.fixture(scope="session")
def console():
    OUT.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="spc-e2e-home-"))
    c = Console(home, OUT / "server.log")
    c.start()
    load_samples(c)
    yield c
    c.stop()
    shutil.rmtree(home, ignore_errors=True)


# ---------------------------------------------------------------------------- 浏览器
@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel=os.environ.get("E2E_CHANNEL", "chrome") or None,
                              headless=os.environ.get("E2E_HEADED") != "1",
                              slow_mo=float(os.environ.get("E2E_SLOWMO") or 0))
        yield b
        b.close()


# 第一次打开时不弹新手引导：只把“看过引导”记进 localStorage（和用户点过“跳过”效果相同）
_INIT = """
try { window.__AI_DRIVE_POLL_WAIT = 0;   // AI 操作页面的轮询改成短问（“网络空闲”等待不被挂着的请求挡住）
      localStorage.setItem('spc-tour-done', 'true');
      localStorage.setItem('spc-guide-seen', JSON.stringify({data:true,method:true,sim:true,empirical:true,export:true}));
      if (%(en)s) localStorage.setItem('spc-lang', 'en'); } catch (e) {}
"""


class Ui:
    """一个用例里的浏览器页面 + 这个用例收集到的报错、截图、软检查。"""

    def __init__(self, page, ctx, console: Console, lang: str, name: str):
        self.page, self.ctx, self.console, self.lang, self.name = page, ctx, console, lang, name
        self.problems: List[Dict[str, str]] = []      # 浏览器控制台 / 异常 / 网络
        self.allowed_seen: List[Dict[str, str]] = []
        self.shots: List[str] = []
        self.checks: List[str] = []                   # 软检查失败（继续往下测，最后一起报）
        self.notes: List[str] = []
        self.dialogs: List[str] = []
        self._shot_no = 0

    # ------------------------------------------------------------ 记录
    def _rec(self, kind: str, text: str) -> None:
        item = {"kind": kind, "text": (text or "")[:2000], "url": self.page.url if self.page else ""}
        (self.allowed_seen if _allowed(kind, text) else self.problems).append(item)

    def shot(self, label: str, full_page: bool = False) -> str:
        self._shot_no += 1
        safe = re.sub(r"[^\w\u4e00-\u9fff.-]+", "_", f"{self.name}--{self._shot_no:02d}-{label}")[:150] + ".png"
        try:
            self.page.screenshot(path=str(SHOTS / safe), full_page=full_page)
            self.shots.append(safe)
        except Exception as e:   # noqa: BLE001
            self.notes.append(f"截图 {label} 失败：{e}")
        return safe

    def check(self, cond: bool, what: str) -> bool:
        """软检查：不满足时记下来、继续测，用例结束时一起报“有问题”。"""
        if not cond:
            self.checks.append(what)
        return bool(cond)

    def note(self, text: str) -> None:
        self.notes.append(text)

    def new_problems_since(self, n: int) -> List[Dict[str, str]]:
        return self.problems[n:]


def _attach(ui: Ui, page) -> None:
    def on_console(msg):
        if msg.type in ("error", "warning"):
            loc = msg.location or {}
            where = f" @ {loc.get('url', '')}:{loc.get('lineNumber', '')}" if loc else ""
            ui._rec("console-" + msg.type, msg.text + where)

    def on_pageerror(err):
        ui._rec("pageerror", f"{err.name}: {err.message}\n{(err.stack or '')[:1500]}")

    def on_response(resp):
        if resp.status >= 400:
            body = ""
            try:
                body = resp.text()[:600]
            except Exception:   # noqa: BLE001
                pass
            ui._rec("http", f"{resp.status} {resp.request.method} {resp.url} {body}")

    def on_requestfailed(req):
        # 下载、页面跳转时浏览器主动取消的请求不算
        f = req.failure or ""
        if "ERR_ABORTED" in f:
            return
        ui._rec("http", f"请求失败 {req.method} {req.url} {f}")

    def on_dialog(d):
        ui.dialogs.append(f"{d.type}: {d.message}")
        try:
            d.accept()
        except Exception:   # noqa: BLE001
            pass

    page.on("console", on_console)
    page.on("pageerror", on_pageerror)
    page.on("response", on_response)
    page.on("requestfailed", on_requestfailed)
    page.on("dialog", on_dialog)


def open_ui(browser, console: Console, lang: str, name: str) -> Ui:
    ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, accept_downloads=True,
                              locale="en-US" if lang == "en" else "zh-CN", timezone_id="Asia/Shanghai")
    ctx.add_init_script(_INIT % {"en": "true" if lang == "en" else "false"})
    if name.startswith("test_g3"):
        # 新界面出结果后设置栏自动收起。g3 组反复改设置，相当于用户按过一次“改设置”（按过就不再自动收起）；自动收起本身由主流程用例检查
        ctx.add_init_script("""document.addEventListener("pageshown", () => document.querySelectorAll(".grid2").forEach(g => { g._keepForm = true; }));""")
    ctx.set_default_timeout(20000)
    page = ctx.new_page()
    ui = Ui(page, ctx, console, lang, name)
    _attach(ui, page)
    _update_prompt(ui)
    login(ui)
    return ui


def login(ui: Ui) -> None:
    """用本次启动的令牌打开控制台（服务器把令牌换成 Cookie 后跳回 /），等首页画好。"""
    page = ui.page
    page.goto(ui.console.login_url)
    page.wait_for_url(re.compile(r"/(#.*)?$"))
    page.get_by_role("navigation").wait_for(state="visible")
    page.wait_for_load_state("networkidle")


def _update_prompt(ui: Ui) -> None:
    """第一次打开约 4 秒后会弹“要自动检查更新吗？”（记在服务器上，只问一次）：
    不管什么时候弹出来，都像用户一样点“不用，我自己检查”。"""
    page = ui.page
    dlg = page.get_by_role("dialog", name=re.compile("要自动检查更新吗|Check for updates automatically"))
    no = dlg.get_by_role("button", name=re.compile("^(不用，我自己检查|No, I'll check myself)$"))

    def answer():
        no.click()
        ui.notes.append("弹出“要自动检查更新吗？”，点了“不用，我自己检查”")

    page.add_locator_handler(dlg, answer)


@pytest.fixture
def lang(request):
    return getattr(request, "param", "zh")


@pytest.fixture
def ui(request, browser, console, lang):
    name = re.sub(r"[^\w\u4e00-\u9fff\[\]-]+", "_", request.node.name)
    load_samples(console)
    u = open_ui(browser, console, lang, name)
    request.node._ui = u
    yield u
    u.shot("结束", full_page=True)
    try:
        u.ctx.close()
    except Exception:   # noqa: BLE001
        pass
    bad = u.problems
    msgs = []
    if bad:
        msgs.append("浏览器里有报错（控制台 error/warning、未捕获异常或网络 4xx/5xx）：\n"
                    + "\n".join(f"  [{p['kind']}] {p['text'][:400]}" for p in bad[:20]))
    if u.checks:
        msgs.append("检查没通过：\n" + "\n".join(f"  - {c}" for c in u.checks))
    if msgs:
        pytest.fail("\n".join(msgs), pytrace=False)


# ---------------------------------------------------------------------------- 结果汇总
_RESULTS: Dict[str, Dict[str, Any]] = {}


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    r = _RESULTS.setdefault(item.nodeid, {"name": item.nodeid, "title": (item.function.__doc__ or "").strip().split("\n")[0],
                                         "status": "通过", "duration_s": 0.0, "errors": [], "console": [],
                                         "allowed": [], "screenshots": [], "checks": [], "notes": [], "dialogs": []})
    r["duration_s"] = round(r["duration_s"] + rep.duration, 2)
    if rep.skipped:
        r["status"] = "没测"
        reason = rep.longrepr[2] if isinstance(rep.longrepr, tuple) else str(rep.longrepr)
        r["errors"].append(f"没测：{reason}")
    elif rep.failed:
        r["status"] = "有问题"
        r["errors"].append(f"[{rep.when}] " + str(rep.longreprtext)[-6000:])
    u = getattr(item, "_ui", None)
    if u is not None and rep.when == "teardown":
        r.update(console=u.problems, allowed=u.allowed_seen, screenshots=u.shots, checks=u.checks, notes=u.notes, dialogs=u.dialogs)


def pytest_sessionfinish(session, exitstatus):
    OUT.mkdir(parents=True, exist_ok=True)
    rows = list(_RESULTS.values())
    meta = {"run_number": os.environ.get("GITHUB_RUN_NUMBER", ""), "run_id": os.environ.get("GITHUB_RUN_ID", ""),
            "sha": os.environ.get("GITHUB_SHA", "") or _git_sha(), "ref": os.environ.get("GITHUB_REF_NAME", ""),
            "finished": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
            "totals": {k: sum(1 for x in rows if x["status"] == k) for k in ("通过", "有问题", "没测")},
            "allowed_rules": [{"kind": k, "pattern": rx, "reason": why} for k, rx, why in ALLOWED]}
    (OUT / "summary.json").write_text(json.dumps({"meta": meta, "tests": rows}, ensure_ascii=False, indent=1), encoding="utf-8")


def _git_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True).strip()
    except Exception:   # noqa: BLE001
        return ""
