"""多模型对比的数据：从官方来源下载 7 份公开数据（按 datasets.json 里的 SHA-256 校验），转成 CSV 放在结果文件夹里。

这些数据的许可是 GPL（R 包 qcc、MSQC 和 R 自带的 datasets 包），和仓库 datasets/README.md 的做法一样不放进仓库。
- .rda 文件用仓库 datasets/download.py 里的 rda_to_csv 转换（控制台“公开数据集目录”用的同一个读取器）；
- R 自带数据（sleep、PlantGrowth、ToothGrowth）在 R 源码里写成一小段 R 代码，这里用一个只认得
  data.frame / c / factor / gl / rep / rep.int / a:b 的小解释器读出来（不执行任何代码；文件先按哈希校验）。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BENCH = Path(__file__).resolve().parents[3] / "benchmark" / "multimodel"
MAX_BYTES = 1024 * 1024


class DataError(Exception):
    pass


def manifest() -> Dict[str, Any]:
    return json.loads((BENCH / "datasets.json").read_text(encoding="utf-8"))


def csv_path(data_dir: Path, name: str) -> Path:
    return Path(data_dir) / f"{name}.csv"


def missing(data_dir: Path, names: List[str]) -> List[str]:
    return [n for n in names if not csv_path(data_dir, n).is_file()]


# ====================================================================== 读 CSV
def read_csv(data_dir: Path, name: str) -> Tuple[List[str], List[List[str]]]:
    with open(csv_path(data_dir, name), newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    if not rows:
        raise DataError(f"{name}.csv 是空的")
    return rows[0], rows[1:]


def csv_text(data_dir: Path, name: str) -> str:
    return csv_path(data_dir, name).read_text(encoding="utf-8").strip()


def columns(data_dir: Path, name: str) -> Dict[str, Any]:
    """转成控制台数据集的列：全是数字（或 NA）的列为 float 数组，其他为字符串。"""
    import numpy as np
    header, rows = read_csv(data_dir, name)
    out: Dict[str, Any] = {}
    for j, h in enumerate(header):
        vals = [r[j] if j < len(r) else "" for r in rows]
        try:
            out[h] = np.array([float("nan") if v in ("", "NA") else float(v) for v in vals], dtype=float)
        except ValueError:
            out[h] = vals
    return out


# ====================================================================== R 源码里的数据（很小的解释器）
_TOK = re.compile(r"\s*(?:(?P<num>-?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?|-?\.\d+)|(?P<str>\"[^\"]*\")|"
                  r"(?P<name>[A-Za-z_.][A-Za-z0-9_.]*)|(?P<op><-|[(),=:]))")


def _tokens(src: str) -> List[Tuple[str, str]]:
    src = re.sub(r"#[^\n]*", "", src)
    out, i = [], 0
    while i < len(src):
        if src[i].isspace():
            i += 1
            continue
        m = _TOK.match(src, i)
        if not m or m.end() == i:
            raise DataError(f"R 数据文件里有看不懂的内容：{src[i:i + 20]!r}")
        kind = m.lastgroup
        out.append((kind, m.group(kind)))
        i = m.end()
    return out


class _Parser:
    FUNCS = ("data.frame", "c", "factor", "gl", "rep", "rep.int")

    def __init__(self, toks):
        self.t, self.i = toks, 0

    def peek(self, k=0):
        return self.t[self.i + k] if self.i + k < len(self.t) else (None, None)

    def take(self, val=None):
        tok = self.peek()
        if tok[0] is None or (val is not None and tok[1] != val):
            raise DataError(f"R 数据文件格式不对（需要 {val}，实际 {tok[1]}）")
        self.i += 1
        return tok

    def expr(self):
        kind, val = self.peek()
        if kind == "num":
            self.take()
            left: Any = [float(val)]
        elif kind == "str":
            self.take()
            left = [val[1:-1]]
        elif kind == "name" and val in self.FUNCS and self.peek(1)[1] == "(":
            left = self.call()
        else:
            raise DataError(f"R 数据文件里有不支持的写法：{val}")
        if self.peek()[1] == ":":
            self.take(":")
            right = self.expr()
            a, b = int(left[0]), int(right[0])
            left = [float(x) for x in (range(a, b + 1) if b >= a else range(a, b - 1, -1))]
        return left

    def call(self):
        name = self.take()[1]
        self.take("(")
        pos, kw = [], {}
        while self.peek()[1] != ")":
            if self.peek()[0] == "name" and self.peek(1)[1] == "=":
                key = self.take()[1]
                self.take("=")
                kw[key] = self.expr()
            else:
                pos.append(self.expr())
            if self.peek()[1] == ",":
                self.take(",")
        self.take(")")
        return _apply(name, pos, kw)


def _labels(codes, levels, labels):
    lv = [int(x) for x in levels]
    lab = [str(x) for x in labels] if labels else [str(int(x)) for x in levels]
    m = dict(zip(lv, lab))
    return [m[int(c)] for c in codes]


def _apply(name, pos, kw):
    if name == "c":
        out = []
        for p in pos:
            out += p
        return out
    if name == "factor":
        x = pos[0]
        levels = kw.get("levels") or sorted(set(x))
        return {"factor": _labels(x, levels, kw.get("labels"))}
    if name == "gl":
        n, k = int(pos[0][0]), int(pos[1][0])
        codes = [float(i) for i in range(1, n + 1) for _ in range(k)]
        return {"factor": _labels(codes, [float(i) for i in range(1, n + 1)], kw.get("labels"))}
    if name == "rep.int":
        return pos[0] * int(pos[1][0])
    if name == "rep":
        x = pos[0]
        each = int(kw["each"][0]) if "each" in kw else 1
        times = int((kw.get("times") or (pos[1] if len(pos) > 1 else [1]))[0])
        return [v for v in x for _ in range(each)] * times
    if name == "data.frame":
        return {"frame": {k: (v["factor"] if isinstance(v, dict) else v) for k, v in kw.items()}}
    raise DataError(f"不支持的 R 函数 {name}")


def r_source_frame(src: str) -> Dict[str, List[Any]]:
    toks = _tokens(src)
    if len(toks) < 3 or toks[0][0] != "name" or toks[1][1] != "<-":
        raise DataError("R 数据文件应为 名称 <- data.frame(...)")
    p = _Parser(toks[2:])
    v = p.expr()
    if p.peek()[0] is not None or not isinstance(v, dict) or "frame" not in v:
        raise DataError("R 数据文件里不是一个 data.frame")
    frame = v["frame"]
    if len({len(c) for c in frame.values()}) != 1:
        raise DataError("R 数据文件里各列长度不一致")
    return frame


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else repr(v)
    return str(v)


def write_frame(path: Path, frame: Dict[str, List[Any]]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(list(frame))
        for row in zip(*frame.values()):
            w.writerow([_fmt(v) for v in row])


# ====================================================================== 下载
def _download_script():
    from spc_lab.studio import samples
    mod = samples._download_script()
    if mod is None:
        raise DataError("找不到仓库里的 datasets/download.py（请在源码文件夹里运行）")
    return mod


def rda_matrix(raw_path: Path, name: str) -> Dict[str, List[Any]]:
    """.rda 里的数值矩阵（带 dim 和列名）转成按列的表；用 download.py 的 XDR 读取器，不执行任何 R 代码。"""
    import bz2
    import gzip
    import lzma
    mod = _download_script()
    raw = raw_path.read_bytes()
    if raw[:3] == b"BZh":
        raw = bz2.BZ2Decompressor().decompress(raw, mod.MAX_RDA_BYTES)
    elif raw[:2] == b"\x1f\x8b":
        raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read(mod.MAX_RDA_BYTES)
    elif raw[:6] == b"\xfd7zXZ\x00":
        raw = lzma.LZMADecompressor().decompress(raw, mod.MAX_RDA_BYTES)
    if not raw.startswith((b"RDX2\nX\n", b"RDX3\nX\n")):
        raise DataError(f"{name}：不是 XDR 格式的 .rda")
    r = mod._RReader(raw[7:])
    r.header()
    top = r.item()
    for obj_name, obj in (top[1] if isinstance(top, tuple) else []):
        if obj_name != name or not isinstance(obj, dict) or obj.get("type") not in ("real", "int"):
            continue
        dim = (obj["attrs"].get("dim") or {}).get("values")
        if not dim or len(dim) != 2:
            break
        n, p = int(dim[0]), int(dim[1])
        dn = (obj["attrs"].get("dimnames") or {}).get("values") or [None, None]
        cols = (dn[1] or {}).get("values") if isinstance(dn[1], dict) else None
        cols = cols or [f"x{j + 1}" for j in range(p)]
        vals = obj["values"]
        return {cols[j]: [float(v) for v in vals[j * n:(j + 1) * n]] for j in range(p)}
    raise DataError(f"{name}：.rda 里没有数据表或数值矩阵")


def _fetch(url: str, dest: Path) -> None:
    _download_script().fetch(url, str(dest), MAX_BYTES)


def convert(name: str, info: Dict[str, Any], raw_path: Path, data_dir: Path) -> Path:
    """校验并把一份原始文件转成 data_dir/<name>.csv。"""
    digest = hashlib.sha256(raw_path.read_bytes()).hexdigest()
    if digest != info["sha256"]:
        raise DataError(f"{name}：下载的文件 SHA-256 不一致（{digest[:12]}…，应为 {info['sha256'][:12]}…），已停止。"
                        "可能是来源更新了文件，请先核对。")
    out = csv_path(data_dir, name)
    if info["format"] == "rda":
        with tempfile.TemporaryDirectory() as td:
            written = _download_script().rda_to_csv(str(raw_path), td)
            match = [p for p in written if Path(p).stem == name] or written
            if match:
                out.write_text(Path(match[0]).read_text(encoding="utf-8"), encoding="utf-8")
            else:   # 不是数据框：可能是数值矩阵（例如 MSQC 的 bimetal1）
                write_frame(out, rda_matrix(raw_path, name))
    elif info["format"] == "r_source":
        write_frame(out, r_source_frame(raw_path.read_text(encoding="utf-8")))
    else:
        raise DataError(f"{name}：不认识的格式 {info['format']}")
    header, rows = read_csv(data_dir, name)
    if len(rows) != int(info["rows"]):
        raise DataError(f"{name}：转出 {len(rows)} 行，应为 {info['rows']} 行")
    return out


def prepare(data_dir: Path, names: Optional[List[str]] = None, fetcher=None, log=print) -> List[Path]:
    """下载并转换（已经有 CSV 的跳过）。fetcher(url, dest) 可在测试里替换。"""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    m = manifest()["datasets"]
    names = names or list(m)
    fetch = fetcher or _fetch
    done = []
    for name in names:
        info = m[name]
        if csv_path(data_dir, name).is_file():
            done.append(csv_path(data_dir, name))
            continue
        raw = data_dir / ("_raw_" + name + (".rda" if info["format"] == "rda" else ".R"))
        log(f"  下载 {name}：{info['url']}（许可：{info['license']}）")
        fetch(info["url"], raw)
        try:
            done.append(convert(name, info, raw, data_dir))
        finally:
            if raw.exists():
                raw.unlink()
    return done


def frame_text(frame: Dict[str, List[Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(list(frame))
    for row in zip(*frame.values()):
        w.writerow([_fmt(v) for v in row])
    return buf.getvalue()
