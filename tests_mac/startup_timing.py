"""Mac 上量“双击到能用”要多久：装好的程序、有很多已保存数据的个人文件夹（模拟用了一段时间的用户）。

每个安装包（--dmg 名字=路径，可给几个，例如改之前、改之后）各启动 --runs 次（第一次和之后几次分开看），每次记：
- 窗口出现：屏幕上出现属于这个程序、宽度超过 400 像素的窗口；
- 窗口里有内容：窗口截图里和底色不同的像素超过 5%（白屏 / 空白窗口不算）；
- 服务就绪：启动令牌文件写出来、本机服务能应答；
- 首页能用：桌面版日志里网页报回的“页面计时”（新版才有），以及用 Chrome 打开同一个服务时，
  左侧导航出现、首页“份数据”显示出全部已保存的数据集所用的时间（两个版本都能量，含各个请求的耗时）。
--proxy：另外再量一遍“系统设了网页代理”的情况（本机起一个每个连接慢 0.3 秒的代理，记下有没有发往 127.0.0.1 的请求经过它），
模拟装了代理软件的电脑。结束时把代理设置恢复成关闭。

只用模拟数据：不含任何用户自己的统计方法或数据。结果写到 --out/summary.json，截图在 --out/screen/。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import socketserver
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

ap = argparse.ArgumentParser()
ap.add_argument("--dmg", action="append", required=True, help="名字=安装包路径")
ap.add_argument("--out", required=True)
ap.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent))
ap.add_argument("--runs", type=int, default=3)
ap.add_argument("--proxy", action="store_true")
ap.add_argument("--datasets", type=int, default=18)
ap.add_argument("--max-seconds", type=float, default=0, help="大于 0 时：任何一次“窗口里有内容”超过这么多秒（或没出内容），返回 1")
ARGS = ap.parse_args()

OUT = Path(ARGS.out).resolve()
SCREEN = OUT / "screen"
LOGS = OUT / "logs"
for d in (OUT, SCREEN, LOGS):
    d.mkdir(parents=True, exist_ok=True)
REPO = Path(ARGS.repo).resolve()
RESULT: Dict[str, Any] = {"runs": [], "notes": [], "populate": {}}
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def sh(cmd: List[str], timeout: float = 120, env: Optional[dict] = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired as e:
        return subprocess.CompletedProcess(cmd, 124, e.stdout or "", f"超时 {timeout}s")


def note(t: str) -> None:
    print(t, flush=True)
    RESULT["notes"].append(t)


# ------------------------------------------------------------------ 个人文件夹：很多已保存的数据集、几个自定义统计量
POPULATE = r'''
import json, sys, time, numpy as np
from collections import OrderedDict
from spc_lab.studio import library, method_api
from spc_lab.studio.store import STORE
n = int(sys.argv[1]); rng = np.random.default_rng(7); out = {"datasets": 0, "cells": 0, "methods": 0, "errors": []}
t = time.time()
for i in range(n):
    rows, cols = (10000, 25) if i % 3 else (20000, 12)
    c = OrderedDict((f"x{j}", np.round(rng.normal(size=rows) * 3.7 + 100, 6)) for j in range(cols))
    c["班次"] = [("甲", "乙", "丙")[k % 3] for k in range(rows)]
    ds = STORE.add(f"已保存的数据{i + 1}", c, "imported", {})
    library.save_dataset(ds); STORE.remove(ds.id)
    out["datasets"] += 1; out["cells"] += rows * (cols + 1)
for k, txt in enumerate(["stat = x[0]", "stat = abs(x[0])", "stat = x[0] ** 2"]):
    try:
        method_api.save_api({"kind": "formula", "text": txt, "dim": 1, "name": f"自定义统计量{k + 1}"}); out["methods"] += 1
    except Exception as e:
        out["errors"].append(f"统计量{k + 1}：{e}")
out["seconds"] = round(time.time() - t, 1)
print(json.dumps(out, ensure_ascii=False))
'''


def populate(home: Path) -> Dict[str, Any]:
    env = {**os.environ, "SPC_LAB_HOME": str(home / ".spc-lab"), "HOME": str(home), "PYTHONPATH": str(REPO / "spc-lab")}
    r = sh([sys.executable, "-c", POPULATE, str(ARGS.datasets)], timeout=900, env=env)
    try:
        info = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:   # noqa: BLE001
        info = {"error": (r.stdout + r.stderr)[-2000:]}
    size = sum(f.stat().st_size for f in (home / ".spc-lab").rglob("*") if f.is_file())
    info["mb"] = round(size / 1e6, 1)
    return info


# ------------------------------------------------------------------ 装程序
def install(label: str, dmg: Path, dest: Path) -> Path:
    mnt = OUT / f"mnt-{label}"
    mnt.mkdir(exist_ok=True)
    r = sh(["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", str(mnt), str(dmg)], timeout=300)
    if r.returncode:
        raise RuntimeError(f"挂载 {dmg.name} 失败：{r.stderr}")
    try:
        app = next(mnt.glob("*.app"))
        target = dest / f"{label}.app"
        if target.exists():
            shutil.rmtree(target)
        sh(["ditto", str(app), str(target)], timeout=600)
    finally:
        sh(["hdiutil", "detach", str(mnt), "-force"], timeout=120)
    return target


# ------------------------------------------------------------------ 窗口与截图
def windows(pid: int) -> List[Dict[str, Any]]:
    try:
        import Quartz
    except Exception:   # noqa: BLE001
        return []
    out = []
    for w in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID) or []:
        if int(w.get("kCGWindowOwnerPID", 0)) == pid and int(w.get("kCGWindowLayer", 0)) == 0:
            b = w.get("kCGWindowBounds") or {}
            out.append({"x": int(b.get("X", 0)), "y": int(b.get("Y", 0)), "w": int(b.get("Width", 0)), "h": int(b.get("Height", 0)),
                        "title": str(w.get("kCGWindowName") or ""), "id": int(w.get("kCGWindowNumber", 0))})
    return [w for w in out if w["w"] > 400 and w["h"] > 300]


def painted(win: Dict[str, Any], path: Path) -> Optional[float]:
    """窗口内容区（去掉标题栏）里和底色不同的像素比例；截不了图返回 None。"""
    # 只截这个窗口本身（-l 窗口编号）：盖在上面的别的窗口（例如系统的“无法打开”提示）不会算进来
    if win.get("id"):
        r = sh(["screencapture", "-x", "-o", "-l", str(win["id"]), str(path)], timeout=30)
    else:
        x, y, w, h = win["x"], win["y"] + 30, win["w"], win["h"] - 30
        r = sh(["screencapture", "-x", "-R", f"{x},{y},{w},{h}", str(path)], timeout=30)
    if r.returncode or not path.exists():
        return None
    try:
        from PIL import Image
        im = Image.open(path).convert("RGB")
        if win.get("id"):   # 去掉标题栏（窗口截图按屏幕像素，标题栏约占窗口高度的 28/窗口点数）
            top = int(round(im.height * 30 / max(win["h"], 1)))
            im = im.crop((0, top, im.width, im.height))
        im.thumbnail((400, 400))
        px = list(im.get_flattened_data()) if hasattr(im, "get_flattened_data") else list(im.getdata())
        from collections import Counter
        bg = Counter(px).most_common(1)[0][0]
        diff = sum(1 for p in px if abs(p[0] - bg[0]) + abs(p[1] - bg[1]) + abs(p[2] - bg[2]) > 40)
        return diff / len(px)
    except Exception:   # noqa: BLE001
        return None


def pid_of(app: Path) -> int:
    r = sh(["pgrep", "-f", str(app / "Contents" / "MacOS" / "spc-console")], timeout=10)
    ps = [int(x) for x in r.stdout.split() if x.strip().isdigit()]
    return ps[0] if ps else 0


def tokens(spc: Path) -> Dict[str, float]:
    d = spc / "launch"
    return {p.name: p.stat().st_mtime for p in d.glob("*.token")} if d.is_dir() else {}


# ------------------------------------------------------------------ 一个慢代理（看本机请求会不会经过系统代理）
class Proxy:
    def __init__(self, delay: float = 0.3):
        self.delay, self.hits, self.local_hits = delay, 0, 0
        outer = self

        class H(socketserver.BaseRequestHandler):
            def handle(self):
                c = self.request
                c.settimeout(30)
                try:
                    head = b""
                    while b"\r\n\r\n" not in head:
                        b = c.recv(65536)
                        if not b:
                            return
                        head += b
                    line = head.split(b"\r\n", 1)[0].decode("latin-1")
                    outer.hits += 1
                    m, target = line.split(" ")[:2]
                    if "127.0.0.1" in target or "localhost" in target:
                        outer.local_hits += 1
                    time.sleep(outer.delay)
                    if m == "CONNECT":
                        host, port = target.rsplit(":", 1)
                        u = socket.create_connection((host, int(port)), timeout=30)
                        c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                        rest = b""
                    else:
                        mm = re.match(r"https?://([^/:]+)(?::(\d+))?(/.*)?", target)
                        host, port, path = mm.group(1), int(mm.group(2) or 80), mm.group(3) or "/"
                        u = socket.create_connection((host, port), timeout=30)
                        rest = head.replace(target.encode("latin-1"), path.encode("latin-1"), 1)
                    if rest:
                        u.sendall(rest)
                    pump(c, u)
                except Exception:   # noqa: BLE001
                    pass

        def pump(a, b):
            def one(s, d):
                try:
                    while True:
                        x = s.recv(65536)
                        if not x:
                            break
                        d.sendall(x)
                except Exception:   # noqa: BLE001
                    pass
                for z in (s, d):
                    try:
                        z.shutdown(socket.SHUT_RDWR)
                    except Exception:   # noqa: BLE001
                        pass
            t = threading.Thread(target=one, args=(b, a), daemon=True)
            t.start()
            one(a, b)
            t.join(5)

        socketserver.ThreadingTCPServer.allow_reuse_address = True
        self.srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def services(self) -> List[str]:
        r = sh(["networksetup", "-listallnetworkservices"], timeout=30)
        return [s.strip() for s in r.stdout.splitlines()[1:] if s.strip() and not s.startswith("*")]

    def on(self) -> None:
        for s in self.services():
            for kind in ("-setwebproxy", "-setsecurewebproxy"):
                sh(["sudo", "-n", "networksetup", kind, s, "127.0.0.1", str(self.port)], timeout=30)
            sh(["sudo", "-n", "networksetup", "-setproxybypassdomains", s, "*.local", "169.254/16"], timeout=30)
        time.sleep(2)
        r = sh(["scutil", "--proxy"], timeout=30)
        note("系统代理已设：" + " ".join(r.stdout.split())[:400])

    def off(self) -> None:
        for s in self.services():
            for kind in ("-setwebproxystate", "-setsecurewebproxystate"):
                sh(["sudo", "-n", "networksetup", kind, s, "off"], timeout=30)


# ------------------------------------------------------------------ 一次启动
def chrome_usable(port: int, token: str, expect_ds: int, tag: str) -> Dict[str, Any]:
    from playwright.sync_api import sync_playwright
    res: Dict[str, Any] = {}
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True, args=["--no-proxy-server"])
        ctx = b.new_context(viewport={"width": 1440, "height": 900})
        ctx.add_init_script("try{window.__AI_DRIVE_POLL_WAIT=0;localStorage.setItem('spc-update-asked','1');localStorage.setItem('spc-tour-done','1');}catch(e){}")
        page = ctx.new_page()
        reqs: List[Dict[str, Any]] = []
        page.on("requestfinished", lambda r: reqs.append({"url": r.url.split("?")[0].split(str(port), 1)[-1], "method": r.method,
                                                         "ms": round((r.timing or {}).get("responseEnd", 0), 1)}))
        t0 = time.time()
        page.goto(f"http://127.0.0.1:{port}/?t={token}", timeout=120000)
        page.get_by_role("navigation").wait_for(state="visible", timeout=120000)
        res["nav_s"] = round(time.time() - t0, 2)
        try:
            page.wait_for_function(f"() => {{ const s = document.getElementById('statDs'); return s && +s.textContent >= {expect_ds}; }}",
                                   timeout=120000)
            res["datasets_shown_s"] = round(time.time() - t0, 2)
        except Exception as e:   # noqa: BLE001
            res["datasets_shown_s"] = None
            res["datasets_note"] = str(e)[:200]
        try:
            page.wait_for_load_state("networkidle", timeout=60000)
            res["idle_s"] = round(time.time() - t0, 2)
        except Exception:   # noqa: BLE001
            res["idle_s"] = None
        res["stat_ds"] = page.evaluate("() => (document.getElementById('statDs') || {}).textContent")
        page.screenshot(path=str(SCREEN / f"{tag}-chrome.png"))
        res["n_requests"] = len(reqs)
        res["slowest"] = sorted(reqs, key=lambda r: -r["ms"])[:10]
        ctx.close()
        b.close()
    return res


def launch_once(label: str, app: Path, home: Path, k: int, proxy: Optional[Proxy], expect_ds: int) -> Dict[str, Any]:
    spc = home / ".spc-lab"
    tag = f"{label}-{home.name}-{'proxy-' if proxy else ''}{k}"
    rec: Dict[str, Any] = {"label": label, "run": k, "proxy": bool(proxy), "window_s": None, "painted_s": None, "ready_s": None}
    before = tokens(spc)
    logp = spc / "desktop.log"
    log_before = logp.stat().st_size if logp.exists() else 0
    hits0 = (proxy.hits, proxy.local_hits) if proxy else (0, 0)
    t0 = time.time()
    r = sh(["open", "-n", "--env", f"HOME={home}", str(app)], timeout=60)
    if r.returncode:
        rec["error"] = f"open 返回 {r.returncode}：{r.stderr[:300]}"
        return rec
    pid, win, port, token, shots = 0, None, 0, "", 0
    while time.time() - t0 < 120:
        el = time.time() - t0
        pid = pid or pid_of(app)
        if pid and rec["window_s"] is None:
            ws = windows(pid)
            if ws:
                win, rec["window_s"] = ws[0], round(el, 2)
        if win is not None and rec["painted_s"] is None:
            f = SCREEN / f"{tag}-{el:05.1f}s.png"
            frac = painted(win, f)
            if frac is not None and frac > 0.05:
                rec["painted_s"] = round(time.time() - t0, 2)
                rec["painted_frac"] = round(frac, 3)
            elif shots >= 6 and f.exists():
                f.unlink()   # 只留前几张空白的
            shots += 1
        if rec["ready_s"] is None:
            for n, m in tokens(spc).items():
                if n not in before or m > before[n]:
                    p = int(n.split(".")[0])
                    try:
                        _LOCAL.open(f"http://127.0.0.1:{p}/login.html", timeout=3)
                    except Exception:   # noqa: BLE001
                        continue
                    port, token = p, (spc / "launch" / n).read_text(encoding="utf-8").strip()
                    rec["ready_s"] = round(time.time() - t0, 2)
        if rec["painted_s"] is not None and rec["ready_s"] is not None:
            break
        time.sleep(0.2)
    time.sleep(3)
    if win is not None:
        painted(win, SCREEN / f"{tag}-final.png")
    log = logp.read_text(encoding="utf-8", errors="replace")[log_before:] if logp.exists() else ""
    rec["log_timing"] = [ln for ln in log.splitlines() if "计时" in ln][-20:]
    (LOGS / f"{tag}-desktop.log").write_text(re.sub(r"t=[A-Za-z0-9_-]{8,}", "t=***", log), encoding="utf-8")
    if proxy:
        rec["proxy_requests"] = proxy.hits - hits0[0]
        rec["proxy_local_requests"] = proxy.local_hits - hits0[1]
    if port:
        try:
            rec["chrome"] = chrome_usable(port, token, expect_ds, tag)
        except Exception as e:   # noqa: BLE001
            rec["chrome"] = {"error": str(e)[:300]}
    exe = app / "Contents" / "MacOS" / "spc-console"
    sh([str(exe), "--stop"], timeout=60, env={**os.environ, "HOME": str(home)})
    for _ in range(40):
        if not pid_of(app):
            break
        time.sleep(0.5)
    else:
        sh(["pkill", "-9", "-f", str(exe)], timeout=10)
    print(json.dumps(rec, ensure_ascii=False), flush=True)
    return rec


def mount(dmg: Path, label: str) -> Optional[Path]:
    mnt = OUT / f"mnt2-{label}"
    mnt.mkdir(exist_ok=True)
    r = sh(["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", str(mnt), str(dmg)], timeout=300)
    if r.returncode:
        note(f"{label}：挂载失败 {r.stderr[:200]}")
        return None
    return next(mnt.glob("*.app"), None)


def fresh_home(name: str) -> Path:
    home = OUT / f"home-{name}"
    if home.exists():
        shutil.rmtree(home)
    (home / "Downloads").mkdir(parents=True)
    return home


def main() -> int:
    dest = OUT / "Applications"
    dest.mkdir(exist_ok=True)
    apps, dmgs = {}, {}
    for spec in ARGS.dmg:
        label, path = spec.split("=", 1)
        dmgs[label] = Path(path)
        apps[label] = install(label, Path(path), dest)
    proxy = Proxy() if ARGS.proxy else None
    prev_home, prev_expect = None, 1
    try:
        for label, app in apps.items():
            # 1. 空的个人文件夹（没存过数据，和刚装好的用户一样），从“应用程序”里打开
            home = fresh_home(f"{label}-empty")
            for k in range(1, ARGS.runs + 1):
                RESULT["runs"].append(dict(launch_once(label, app, home, k, None, 1), scenario="空文件夹·应用程序"))
            # 2. 同上，但系统设了网页代理
            if proxy:
                proxy.on()
                try:
                    for k in range(1, 3):
                        RESULT["runs"].append(dict(launch_once(label, app, home, k, proxy, 1), scenario="空文件夹·系统代理"))
                finally:
                    proxy.off()
            # 3. 同上，直接从挂载着的安装盘里打开（没拖进“应用程序”）
            mapp = mount(dmgs[label], label)
            if mapp is not None:
                try:
                    for k in range(1, 3):
                        RESULT["runs"].append(dict(launch_once(label + "-dmg", mapp, home, k, None, 1), scenario="空文件夹·安装盘里"))
                finally:
                    sh(["hdiutil", "detach", str(mapp.parent), "-force"], timeout=120)
            # 5. 上一个安装包（例如改之前的版本）用过的个人文件夹：设置、窗口存储、保存的数据都是旧版留下的
            if prev_home is not None:
                home = fresh_home(f"{label}-prev")
                shutil.rmtree(home)
                shutil.copytree(prev_home, home, symlinks=True)
                for k in range(1, 3):
                    RESULT["runs"].append(dict(launch_once(label, app, home, k, None, prev_expect), scenario="旧版用过的文件夹·应用程序"))
            # 4. 存了很多数据的个人文件夹
            if ARGS.datasets > 0:
                home = fresh_home(f"{label}-full")
                info = populate(home)
                RESULT["populate"][label] = info
                note(f"{label}：个人文件夹里放了 {info}")
                expect = int(info.get("datasets") or 0)
                for k in range(1, 3):
                    RESULT["runs"].append(dict(launch_once(label, app, home, k, None, expect), scenario="很多已保存数据·应用程序"))
                if prev_home is None:
                    prev_home, prev_expect = home, expect
    finally:
        if proxy:
            proxy.off()
        slow = [r for r in RESULT["runs"] if ARGS.max_seconds > 0 and (r.get("painted_s") is None or r["painted_s"] > ARGS.max_seconds)]
        RESULT["max_seconds"] = ARGS.max_seconds
        RESULT["too_slow"] = [f"{r.get('scenario')} 第 {r['run']} 次：{r.get('painted_s')}" for r in slow]
        (OUT / "summary.json").write_text(json.dumps(RESULT, ensure_ascii=False, indent=1), encoding="utf-8")
    if slow:
        print("窗口出内容太慢：" + "；".join(RESULT["too_slow"]), flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
