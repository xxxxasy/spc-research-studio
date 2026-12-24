"""英文界面全面排查（只报告，不判失败）：列出英文界面上还会露出的中文。

用法：python3 tools/i18n_scan_report.py   （在仓库根目录；需要 node）

1. 扫描 static/ 下全部 *.js（按 index.html 的加载顺序）里给人看的中文字面量（字符串和模板字面量的静态片段），
   在 node 里加载全部前端脚本后用 tr() 翻成英文，翻不出来的列出来。下面几种不算：
   - 中英文成对写的：T_("中文", "English")、zhEn(`中文`, `English`)、["中文", "English"]、en ? "English" : "中文"；
   - zh: {...} / xxx_zh: 里的中文（旁边有 en 版）；对象的键；比较、查找用的字面量（=== "中文"、.includes("中文")……）；
   - ALLOW 里登记了理由的（AI 提示词、按语言分开的论文模板、用来匹配后端中文的文字等，不显示在英文界面上）。
2. 扫描 index.html 里的文字和 placeholder / title / aria-label / alt。
3. 后端返回给界面的目录类数据（控制图库、预设结构、故障、因果模板、数据集目录、预设场景）：带中文的字段要有 _en 版，
   或者能被 tr() 翻译。
"""
import html.parser
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "spc-lab"
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from js_literals import load_all_js, node_tr, tokens
from test_panels import STATIC

HAVE_NODE = bool(shutil.which("node"))
CJK = re.compile(r"[\u4e00-\u9fff]")

# 不显示在英文界面上的中文字面量：文件 → {字面量开头: 理由}
ALLOW = {}


def _txt(tok):
    return tok[3] if tok[0] == "str" else "".join(tok[3])


def _englike(v):
    return not CJK.search(v) and bool(re.search(r"[A-Za-z]", v))


def _merge_concat(text, toks):
    """"甲" + "乙" + "丙" 这样纯字面量相加的，合成一个字面量（运行时就是一整句）。"""
    out = []
    for t in toks:
        if out and t[0] == "str" and out[-1][0] == "str" and re.fullmatch(r"\s*\+\s*", text[out[-1][2]:t[1]]):
            p = out[-1]
            out[-1] = ("str", p[1], t[2], p[3] + t[3], p[4])
        else:
            out.append(t)
    return out


def js_candidates(fname, text):
    toks = _merge_concat(text, tokens(text))
    out = []
    for i, tok in enumerate(toks):
        k, s, e, v, opens = tok
        if not CJK.search(_txt(tok)):
            continue
        pre, post = text[max(0, s - 60):s], text[e:e + 60]
        prv = toks[i - 1] if i else None
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        if re.match(r"\s*:", post) and re.search(r"[{,]\s*$", pre):
            continue                                                        # 对象的键
        if nxt and re.fullmatch(r"\s*,\s*", text[e:nxt[1]]) and _englike(_txt(nxt)):
            continue                                                        # ("中文", "English")
        if prv and re.fullmatch(r"\s*:\s*", text[prv[2]:s]) and _englike(_txt(prv)) and re.search(r"\?\s*$", text[max(0, prv[1] - 40):prv[1]]):
            continue                                                        # en ? "English" : "中文"
        if nxt and re.fullmatch(r"\s*:\s*", text[e:nxt[1]]) and _englike(_txt(nxt)) and re.search(r"\?\s*$", pre):
            continue                                                        # zh ? "中文" : "English"
        if re.search(r"(\b|_)zh\s*:\s*$", pre) or any(re.search(r"(\b|_)zh\s*:\s*$", text[max(0, o - 30):o]) for o in opens):
            continue                                                        # zh: … 旁边有 en 版
        if re.search(r"(===|!==|==|!=)\s*$", pre) or re.match(r"\s*(===|!==|==|!=)", post):
            continue
        if re.search(r"\.(includes|startsWith|endsWith|indexOf|split|replace|replaceAll|test|match|has|get|delete)\(\s*$", pre):
            continue
        if re.search(r"\bcase\s*$", pre):
            continue
        allow = ALLOW.get(fname, {})
        if any(_txt(tok).startswith(a) for a in allow):
            continue
        # 拼接的片段（"故障：" + x）：运行时整句才是一个文字节点，单独查对照表没用。
        # 直接交给翻译函数的（tr("故障：") + x）按它自己翻；否则按“片段 + 示例值”整句去翻（对照表的规则能认出来才算有英文）
        wrapped = bool(re.search(r"\b(tr|trx|T|TT|XPL_T|[A-Za-z]+T)\(\s*$", pre))
        left = not wrapped and bool(re.search(r"(?<![+=!<>])\+\s*$", pre))
        right = not wrapped and bool(re.match(r"\s*\+(?![+=])", post))
        out.append({"f": fname, "line": text.count("\n", 0, s) + 1, "k": k, "v": v, "l": left, "r": right, "s": s, "e": e, "q": text[s]})
    return out


class _HtmlTexts(html.parser.HTMLParser):
    SKIP = {"script", "style", "textarea"}

    def __init__(self):
        super().__init__()
        self.stack, self.out = [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        void = tag in ("input", "img", "br", "hr", "meta", "link", "source", "col", "area", "base", "wbr")
        skip = tag in self.SKIP or "data-noi18n" in a or (self.stack and self.stack[-1])
        if not void:
            self.stack.append(bool(skip))
        if skip:
            return
        for k in ("placeholder", "title", "aria-label", "alt"):
            if a.get(k) and CJK.search(a[k]):
                self.out.append((self.getpos()[0], a[k].strip()))

    def handle_endtag(self, tag):
        if self.stack:
            self.stack.pop()

    def handle_data(self, data):
        if self.stack and self.stack[-1]:
            return
        t = data.strip()
        if t and CJK.search(t):
            self.out.append((self.getpos()[0], t))


def html_texts():
    p = _HtmlTexts()
    p.feed((STATIC / "index.html").read_text(encoding="utf-8"))
    return p.out


def untranslated_js():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    order = re.findall(r'<script src="/static/([\w.]+)"', html)
    cands = []
    for f in order:
        cands += js_candidates(f, (STATIC / f).read_text(encoding="utf-8"))
    js = load_all_js() + r"""
const C = %s, out = [];
// 源码里的转义（\\n、\\\\ 等）按 JS 的规则还原成运行时的文字
const cook = (raw, q) => { try { return eval(q + raw + q); } catch (e) { return raw; } };
for (const c of C) {
  const v = c.k === "str" ? cook(c.v, c.q) : c.v.map(x => cook(x, "`"));
  let ok = false;
  const wrap = (s, f) => (c.l ? f : "") + s + (c.r ? f : "");
  for (const fill of ["1", "x", "A", "1.5", "", "x1"]) {
    const s = c.k === "str" ? v : v.join(fill);
    if (!/[\u4e00-\u9fff]/.test(tr(wrap(s, fill || "1")))) { ok = true; break; }
  }
  if (!ok) out.push(c);
}
console.log(JSON.stringify({ errs: LOAD_ERRS, out }));
""" % json.dumps(cands, ensure_ascii=False)
    r = subprocess.run(["node", "-", str(STATIC)], input="process.argv.splice(1, 1);\n" + js, capture_output=True, text=True, timeout=300)
    if r.returncode:
        raise AssertionError(r.stderr[-3000:])
    return json.loads(r.stdout.strip().splitlines()[-1])


def _fmt(x):
    v = x["v"] if x["k"] == "str" else "`" + "${…}".join(x["v"]) + "`"
    return f"{x['f']}:{x['line']} {v[:120]}"


# ---------------------------------------------------------------------------- 后端目录类数据
def backend_catalogs():
    from spc_lab.charts import list_methods
    from spc_lab.studio import api, causal_api, samples, structures
    out = {"methods": [m for m in list_methods() if m.get("origin", "builtin") == "builtin"],
           "faults": api.fault_catalog(), "structures": structures.catalog_api(),
           "causal_templates": causal_api.causal_templates(), "presets": api.presets()}
    try:
        out["data_catalog"] = samples.catalog_api()
    except Exception:   # noqa: BLE001  目录读不到时（例如没有网络缓存）只查其余几项
        pass
    return out


# 不给英文界面看的字段（内部用途、数据本身、给 AI 的提示）
BACKEND_SKIP_KEYS = {"text", "equations", "variables", "names", "columns", "key", "id", "type", "name"}


def backend_missing():
    """[(路径, 中文)]：带中文的字段既没有 _en 版，也不能被 tr() 翻译。"""
    found = []

    def walk(o, path):
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, str) and CJK.search(v):
                    if k.endswith("_en") or k in BACKEND_SKIP_KEYS:
                        continue
                    base = k[:-3] if k.endswith("_zh") else k
                    if f"{base}_en" in o or (k == "zh" and "en" in o):
                        continue
                    found.append((f"{path}.{k}", v))
                elif isinstance(v, (dict, list)):
                    walk(v, f"{path}.{k}")
        elif isinstance(o, list):
            for i, v in enumerate(o):
                if isinstance(v, str) and CJK.search(v):
                    found.append((f"{path}[{i}]", v))
                elif isinstance(v, (dict, list)):
                    walk(v, f"{path}[{i}]")
    walk(backend_catalogs(), "")
    if not found:
        return []
    t = node_tr([v for _, v in found])
    return [(p, v) for p, v in found if CJK.search(t[v])]


def main():
    if not HAVE_NODE:
        print("需要 node，没有找到，跳过。")
        return 0
    d = untranslated_js()
    if d["errs"]:
        print("加载前端脚本出错：", *d["errs"], sep="\n  ")
    js = [_fmt(x) for x in d["out"]]
    texts = html_texts()
    t = node_tr([s for _, s in texts])
    htm = [f"index.html:{ln} {s[:100]}" for ln, s in texts if CJK.search(t[s])]
    be = [f"{p}: {v[:80]}" for p, v in backend_missing()]
    for title, rows in (("前端脚本里没有英文的中文字面量", js), ("index.html 里没有英文的中文", htm),
                        ("后端目录数据里没有英文的中文字段", be)):
        print(f"## {title}（{len(rows)} 条）")
        for r in rows:
            print("- " + r)
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
