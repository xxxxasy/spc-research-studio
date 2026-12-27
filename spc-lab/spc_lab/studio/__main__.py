"""python -m spc_lab.studio [--port 8765] [--no-browser] [--check]"""
import argparse
import errno
import sys

from ..blas_env import limit_blas_threads

limit_blas_threads()   # 须在导入 numpy（下面的 server）之前：限制线性代数库的线程数，免得多线程服务里互相争抢

from .server import serve  # noqa: E402


def self_check() -> int:
    """安装后的快速自检：载入示例数据，画一张控制图、算一次过程能力和一份报告草稿。不开网页服务、不联网。"""
    from . import draft, samples
    from .server import ROUTES
    from .store import STORE
    samples.load_examples()
    shaft = next((d["id"] for d in STORE.list() if "轴径" in d["name"]), None)
    if shaft is None:
        print("自检失败：没有找到示例数据“轴径”。")
        return 1
    steps = [
        ("控制图 X̄-R", "/api/stats/chart", {"dataset": shaft, "chart": "xbar_r", "column": "diameter",
                                              "by": "subgroup", "rules": "we"}),
        ("过程能力", "/api/stats/capability", {"dataset": shaft, "column": "diameter", "lsl": 9.95, "usl": 10.05,
                                             "subgroup": {"column": "subgroup"}}),
    ]
    items = []
    for name, url, req in steps:
        try:
            r = ROUTES[url](req)
        except Exception as e:  # 自检要把任何错误都说清楚
            print(f"自检失败：{name}出错：{e}")
            return 1
        head = ((r.get("interpretation") or {}).get("zh") or {}).get("headline", "")
        print(f"✓ {name}：{head}")
        items.append({"page": name, "config": {"api": url, "request": req},
                      "blocks": [{"type": "insight", "headline": head}]})
    d = draft.build_draft(items, "zh")
    print(f"✓ 报告草稿：{len(d['text'])} 字")
    print("自检通过：控制台可以在这台电脑上运行。")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m spc_lab.studio", description="SPC 科研控制台")
    ap.add_argument("--port", type=int, default=8765, help="本机端口，0 表示随机")
    ap.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    ap.add_argument("--check", action="store_true", help="只做快速自检，不启动网页服务")
    args = ap.parse_args()
    if args.check:
        sys.exit(self_check())
    try:
        serve(args.port, open_browser=not args.no_browser)
    except OSError as e:
        if e.errno != errno.EADDRINUSE or args.port == 0:
            raise
        print(f"端口 {args.port} 已被占用（可能控制台已经开着，可以直接在浏览器打开 http://127.0.0.1:{args.port}/ ）。"
              "这次改用一个空闲端口启动。")
        serve(0, open_browser=not args.no_browser)


if __name__ == "__main__":
    main()
