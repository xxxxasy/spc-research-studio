"""fix2 测试用：从静态 JS 文件里取出一个函数的源码，配上桩在 node 里跑。"""
import json
import shutil
import subprocess
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"
HAVE_NODE = shutil.which("node") is not None


def extract(file: str, head: str) -> str:
    """取出以 head 开头（如 "function estRows("）的整个函数，按花括号配对。"""
    src = (STATIC / file).read_text("utf-8")
    i = src.index(head)
    j = src.index("{", i)
    depth, k = 0, j
    in_str = None
    while k < len(src):
        c = src[k]
        if in_str:
            if c == "\\":
                k += 2
                continue
            if c == in_str:
                in_str = None
        elif c in "\"'":
            in_str = c
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return src[i:k + 1]
        k += 1
    raise ValueError(head)


def run(js: str, timeout: int = 60):
    """跑一段 JS，最后一行输出须是 JSON。"""
    out = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, timeout=timeout)
    if out.returncode:
        raise AssertionError(out.stderr or out.stdout)
    return json.loads(out.stdout.strip().splitlines()[-1])
