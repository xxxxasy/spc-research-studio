"""极简 JS 词法：找出字符串、模板字面量（含静态片段）及其位置，跳过注释和正则字面量。"""
import re
REGEX_PREV = set("(,=:[!&|?{};+-*%<>~^") 
KW = {"return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw", "yield", "await"}

def tokens(src):
    """yield (kind, start, end, value) ; kind in str|tpl ; for tpl value = list of quasis"""
    i, n = 0, len(src)
    last = ""   # last significant char/word
    opens = []  # 当前未闭合的括号位置
    out = []
    def scan_tpl(i):
        # src[i] == '`'
        quasis, cur = [], []
        j = i + 1
        while j < n:
            c = src[j]
            if c == "\\": cur.append(src[j:j+2]); j += 2; continue
            if c == "`": quasis.append("".join(cur)); return j + 1, quasis
            if c == "$" and j + 1 < n and src[j+1] == "{":
                quasis.append("".join(cur)); cur = []
                j = scan_code(j + 2, "}")
                continue
            cur.append(c); j += 1
        quasis.append("".join(cur)); return j, quasis
    def scan_code(i, endch):
        nonlocal last
        depth = 0
        j = i
        while j < n:
            c = src[j]
            if c in " \t\r\n": j += 1; continue
            if src.startswith("//", j):
                k = src.find("\n", j); j = n if k < 0 else k; continue
            if src.startswith("/*", j):
                k = src.find("*/", j + 2); j = n if k < 0 else k + 2; continue
            if c in "\"'":
                k = j + 1
                while k < n and src[k] != c:
                    if src[k] == "\\": k += 1
                    if src[k] == "\n": break
                    k += 1
                out.append(("str", j, k + 1, src[j+1:k], tuple(opens))); j = k + 1; last = "s"; continue
            if c == "`":
                s = j; o = tuple(opens); k, q = scan_tpl(j); out.append(("tpl", s, k, q, o)); j = k; last = "s"; continue
            if c == "/":
                if last == "" or last in REGEX_PREV or last in KW:
                    k = j + 1; incls = False
                    while k < n:
                        ch = src[k]
                        if ch == "\\": k += 2; continue
                        if ch == "[": incls = True
                        elif ch == "]": incls = False
                        elif ch == "/" and not incls: break
                        elif ch == "\n": break
                        k += 1
                    k += 1
                    while k < n and src[k].isalpha(): k += 1
                    j = k; last = "r"; continue
                j += 1; last = "/"; continue
            if endch and depth == 0 and c == endch:
                return j + 1
            if c in "{([": depth += 1; opens.append(j)
            elif c in "})]":
                depth -= 1
                if opens: opens.pop()
            m = re.match(r"[A-Za-z_$][\w$]*", src[j:j+40])
            if m:
                w = m.group(0); last = w if w in KW else "w"; j += len(w); continue
            if c.isdigit(): last = "w"; j += 1; continue
            last = c; j += 1
        return j
    scan_code(0, None)
    return out


# ---------------------------------------------------------------------------- 在 node 里加载全部前端脚本，取 tr() 的英文
def load_all_js():
    """返回 node 脚本前半段：假 DOM + 按 index.html 的顺序加载全部 static/*.js（各自 try），LANG 设为 en。"""
    import json as _json
    import re as _re
    from test_panels import FAKE_DOM, STATIC
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    order = [f for f in _re.findall(r'<script src="/static/([\w.]+)"', html) if f not in ("account.js", "common.js")]
    return FAKE_DOM + r"""
global.addEventListener = () => {}; global.removeEventListener = () => {};
const _gid = document.getElementById.bind(document);
document.getElementById = id => _gid(id) || (() => { const e = document.createElement("div"); e.setAttribute("id", id); return e; })();
document.addEventListener = () => {};
global.location = { hash: "", pathname: "/", search: "", href: "http://localhost/" };
document.documentElement.style.setProperty = () => {}; document.documentElement.style.removeProperty = () => {};
Object.getPrototypeOf(document.body).value = "";
const LOAD_ERRS = [];
for (const f of %s) { try { vm.runInThisContext(fs.readFileSync(dir + "/" + f, "utf8"), { filename: f }); } catch (e) { LOAD_ERRS.push(f + ": " + e.message); } }
LANG = "en";
""" % _json.dumps(order)


def node_tr(strings):
    """{中文: tr(中文)}（英文界面下）。"""
    import json as _json
    import subprocess as _sp
    from test_panels import STATIC
    strings = sorted(set(strings))
    js = load_all_js() + "const S = %s; console.log(JSON.stringify(S.map(s => tr(s))));\n" % _json.dumps(strings, ensure_ascii=False)
    r = _sp.run(["node", "-", str(STATIC)], input="process.argv.splice(1, 1);\n" + js, capture_output=True, text=True, timeout=300)
    if r.returncode:
        raise AssertionError(r.stderr[-3000:])
    return dict(zip(strings, _json.loads(r.stdout.strip().splitlines()[-1])))
