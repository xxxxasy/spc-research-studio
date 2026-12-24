"""fix2 测试用：从静态 JS 文件里取出一个函数的源码，配上桩在 node 里跑。"""
import json
import shutil
import subprocess
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"
HAVE_NODE = shutil.which("node") is not None


def _scan_to_close(src: str, k: int, open_ch: str, close_ch: str) -> int:
    """从 src[k]（= open_ch）起找配对的 close_ch，跳过字符串、模板字符串、注释和正则字面量。"""
    depth = 0
    n = len(src)
    while k < n:
        c = src[k]
        if c in "\"'":
            k += 1
            while k < n and src[k] != c:
                k += 2 if src[k] == "\\" else 1
        elif c == "`":
            k += 1
            while k < n and src[k] != "`":
                if src[k] == "\\":
                    k += 2
                    continue
                if src.startswith("${", k):
                    k = _scan_to_close(src, k + 1, "{", "}")
                k += 1
        elif src.startswith("//", k):
            k = src.find("\n", k)
            if k < 0:
                break
        elif src.startswith("/*", k):
            k = src.index("*/", k) + 1
        elif c == "/":
            j = k - 1
            while j >= 0 and src[j] in " \t":
                j -= 1
            if j < 0 or src[j] in "(,=:[!&|?{};+-*%<>~^\n" or src[j - 5:j + 1] == "return":
                k += 1
                in_cls = False
                while k < n:
                    ch = src[k]
                    if ch == "\\":
                        k += 2
                        continue
                    if ch == "[":
                        in_cls = True
                    elif ch == "]":
                        in_cls = False
                    elif ch == "/" and not in_cls:
                        break
                    k += 1
        elif c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return k
        k += 1
    raise ValueError("没有配对的括号")


def extract(file: str, head: str) -> str:
    """取出以 head 开头（如 "function estRows("）的整个函数：先配参数表的圆括号，再配函数体的花括号。"""
    src = (STATIC / file).read_text("utf-8")
    i = src.index(head)
    p = src.index("(", i)
    q = _scan_to_close(src, p, "(", ")")
    b = src.index("{", q)
    e = _scan_to_close(src, b, "{", "}")
    return src[i:e + 1]


def run(js: str, timeout: int = 60):
    """跑一段 JS，最后一行输出须是 JSON。"""
    out = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, timeout=timeout)
    if out.returncode:
        raise AssertionError(out.stderr or out.stdout)
    return json.loads(out.stdout.strip().splitlines()[-1])
