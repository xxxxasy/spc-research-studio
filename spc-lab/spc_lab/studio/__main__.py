"""python -m spc_lab.studio [--port 8765] [--no-browser]"""
import argparse

from .server import serve


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m spc_lab.studio", description="SPC 模拟工作台")
    ap.add_argument("--port", type=int, default=8765, help="本机端口，0 表示随机")
    ap.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = ap.parse_args()
    serve(args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    main()
