"""在线演示站（服务器版）：在 Hugging Face Spaces 之类的容器里运行真正的控制台网页服务，开启演示模式。

    SPC_LAB_DEMO=1 python run_demo.py            # 监听 0.0.0.0:7860（端口可用环境变量 PORT 改）

与本机版的区别（本机版 server.py 不受影响）：
- 演示模式（spc_lab/studio/demo.py）：AI、联网查文献、Zotero、Obsidian 一律拒绝并提示；不保存任何密钥；
  计算规模和上传大小（5 MB）设上限；
- 监听所有网卡，接受演示站自己的域名（环境变量 SPC_LAB_DEMO_HOSTS 可限定，逗号分隔；不设则接受任何域名），
  跨站请求仍然拒绝（Origin 必须与访问的域名一致）；
- 多用户（SPC_LAB_MULTIUSER=1，Dockerfile 默认打开）：访客要先注册登录，每个账号只看到自己的数据，
  数据文件按账号加密存放（见 spc_lab/studio/auth.py）；设置 SPC_LAB_INVITE 后注册需要邀请码。
  这时定时清空只清理没人用的公共内存，不删除账号（容器重启时 /tmp 里的数据会消失）。
- 不开多用户时（SPC_LAB_MULTIUSER=0）：所有访客共用一份内存数据：每隔 SPC_LAB_DEMO_RESET_MIN 分钟（默认 60）
  清空并重新放入示例数据，个人目录（默认 /tmp/spc-lab）也一并清空。页面横幅会提醒访客不要上传私密数据。
"""
from __future__ import annotations

import os
import shutil
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("SPC_LAB_DEMO", "1")
os.environ.setdefault("SPC_LAB_DEMO_SHARED", "1")
os.environ.setdefault("SPC_LAB_HOME", "/tmp/spc-lab")
os.environ.setdefault("SPC_LAB_MULTIUSER", "1")

HERE = Path(__file__).resolve().parent
for cand in (HERE / "spc-lab", HERE.parents[1] / "spc-lab" if len(HERE.parents) > 1 else None):
    if cand is not None and (cand / "spc_lab").is_dir():
        sys.path.insert(0, str(cand))
        break

from spc_lab.studio import demo, resources, samples, server  # noqa: E402
from spc_lab.studio.store import STORE  # noqa: E402


def allowed_hosts():
    raw = os.environ.get("SPC_LAB_DEMO_HOSTS", "")
    return {h.strip().lower() for h in raw.split(",") if h.strip()}


class DemoHandler(server.Handler):
    """与本机版相同的处理，只放宽“只接受本机访问”这一条（演示站要从外网访问）。"""

    def _check(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        hosts = allowed_hosts()
        if not host or (hosts and host not in hosts):
            self._send(403, {"error": "不接受这个域名的访问"})
            return False
        origin = (self.headers.get("Origin") or "").strip().lower()
        if origin and origin.split("://", 1)[-1] != host:
            self._send(403, {"error": "拒绝跨站请求"})
            return False
        return True

    def _index_html(self) -> bytes:
        return index_html()   # 登录检查照常（多用户时没登录会先转到登录页）


BANNER_HTML = (
    '<div id="spcDemoBanner" role="status" style="position:fixed;left:0;right:0;bottom:0;z-index:9999;'
    'background:#fff7e6;color:#5c3d00;border-top:1px solid #f0c36d;font:13px/1.5 system-ui,sans-serif;'
    'padding:6px 12px;text-align:center">{text}。'
    '<a href="https://github.com/xxxxasy/spc-research-studio" target="_blank" rel="noopener" '
    'style="margin-left:6px;color:#8a5a00">下载本机版</a></div>'
)


def index_html() -> bytes:
    """首页：控制台原样的页面，底部加一条演示横幅。"""
    import html
    page = (server.STATIC / "index.html").read_text(encoding="utf-8")
    text = html.escape((demo.status().get("banner") or {}).get("zh", ""))
    return page.replace("</body>", BANNER_HTML.format(text=text) + "\n</body>", 1).encode("utf-8")


def reset_state() -> None:
    """清空所有访客共用的数据，重新放入示例数据。"""
    STORE.clear()
    if resources.multiuser():
        return   # 多用户：每个账号的数据属于账号自己，不定时删除
    home = Path(os.environ["SPC_LAB_HOME"])
    if home.is_dir() and str(home).startswith(("/tmp/", "/home/user/")):
        shutil.rmtree(home, ignore_errors=True)
    samples.load_examples()


def _reset_loop(minutes: float) -> None:
    while True:
        time.sleep(max(5.0, minutes) * 60)
        try:
            reset_state()
        except Exception as e:   # 清空失败不影响服务
            print("定时清空出错：", e, flush=True)


def make_server(port: int) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer(("0.0.0.0", port), DemoHandler)
    httpd.daemon_threads = True
    return httpd


def main() -> int:
    if not demo.enabled():
        print("请设置 SPC_LAB_DEMO=1 再运行演示站。", flush=True)
        return 2
    demo.apply_caps()
    port = int(os.environ.get("PORT", "7860"))
    httpd = make_server(port)
    samples.load_examples()
    minutes = float(os.environ.get("SPC_LAB_DEMO_RESET_MIN", "60"))
    threading.Thread(target=_reset_loop, args=(minutes,), daemon=True, name="demo-reset").start()
    print(f"SPC 科研控制台在线演示：http://0.0.0.0:{httpd.server_address[1]}/（演示模式，每 {minutes:g} 分钟清空一次数据）", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
