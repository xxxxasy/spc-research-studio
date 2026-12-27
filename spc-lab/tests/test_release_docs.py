"""发布流程、版本号、文档首屏和几处产品流程的小修（第 21–23、18–19 条）。

- release_tools.py：标签与版本号核对、从 CHANGELOG 取说明、收集安装包并写 SHA256；
- 版本号只有一个来源（__init__.py），Inno Setup 默认值、README、CHANGELOG 都跟着它；
- README 首屏面向安装包用户；FAQ 和手册不再让人手动打开 127.0.0.1:8765，也不再说“关掉就没了”；
- 扫描页结果能“＋ 加入报告”，推荐下一步的“加入报告”指向本页按钮；“我该用哪个页面？”出现在三页和教程页。
"""
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import spc_lab
from spc_lab.studio import update_api

LAB = Path(__file__).resolve().parents[1]
REPO = LAB.parent
STATIC = LAB / "spc_lab" / "studio" / "static"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RT = _load(REPO / "desktop" / "release_tools.py", "spc_release_tools")


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


class ReleaseToolsTests(unittest.TestCase):
    def test_version_single_source(self):
        v = spc_lab.__version__
        self.assertEqual(v, "0.4.0")                       # 本轮升到 0.4.0（0.3.0 没有单独发布）
        self.assertEqual(RT.read_version(), v)
        self.assertEqual(update_api.__version__, v)        # “检查更新”和“关于”用的就是它
        iss = read(REPO / "desktop" / "installer_windows.iss")
        self.assertIn(f'#define AppVersion "{v}"', iss)     # Inno Setup 的默认值（CI 里另外用 /DAppVersion 传入）
        spec = read(REPO / "desktop" / "pyinstaller.spec")
        self.assertIn('"CFBundleShortVersionString": VERSION', spec)   # Info.plist 用同一个版本号
        self.assertIn("现在的版本是 " + v, read(REPO / "README.md"))

    def test_check_tag(self):
        self.assertEqual(RT.check_tag("v1.2.3", "1.2.3"), "1.2.3")
        self.assertEqual(RT.check_tag("refs/tags/v1.2.3", "1.2.3"), "1.2.3")
        self.assertEqual(RT.check_tag("v1.2.3-beta.1", "1.2.3-beta.1"), "1.2.3-beta.1")
        for bad in ("1.2.3", "v1.2", "vabc", "v1.2.3;rm", ""):
            with self.assertRaises(SystemExit, msg=bad):
                RT.check_tag(bad, "1.2.3")
        with self.assertRaises(SystemExit):
            RT.check_tag("v1.2.4", "1.2.3")                # 标签和 __version__ 不一致就停下
        self.assertEqual(RT.check_tag("v" + spc_lab.__version__), spc_lab.__version__)

    def test_changelog_section(self):
        text = "# 更新说明\n\n## [1.1.0] — 待发布\n\n- 新的\n\n## [1.0.0] — 2026-01-01\n\n- 旧的\n"
        self.assertEqual(RT.changelog_section(text, "1.1.0"), "- 新的")
        self.assertEqual(RT.changelog_section(text, "1.0.0"), "- 旧的")
        with self.assertRaises(SystemExit):
            RT.changelog_section(text, "1.0")             # 1.0 不能匹配到 1.0.0
        with self.assertRaises(SystemExit):
            RT.changelog_section(text, "2.0.0")
        with self.assertRaises(SystemExit):
            RT.changelog_section("## [3.0.0]\n\n## [2.0.0]\n- x\n", "3.0.0")   # 空的一节不能发布

    def test_current_changelog_makes_notes(self):
        notes = RT.release_notes(spc_lab.__version__)
        for need in ("保存", "旧结果", "macOS 14", "SHA256SUMS.txt", "~/.spc-lab", "保存到我的数据集",
                     f"SPC-Console-{spc_lab.__version__}-macOS-arm64.dmg"):
            self.assertIn(need, notes)
        self.assertNotIn("## [", notes)                    # 只取这一节，不带下一个版本

    def test_collect_checks_sums_and_platforms(self):
        with tempfile.TemporaryDirectory() as d:
            src, dest = Path(d) / "dist", Path(d) / "release"
            names = {"SPC-Console-macOS-arm64": ["SPC-Console-1.0.0-macOS-arm64.dmg"],
                     "SPC-Console-macOS-x86_64": ["SPC-Console-1.0.0-macOS-x86_64.dmg"],
                     "SPC-Console-Windows-x64": ["SPC-Console-1.0.0-Windows-x64-Setup.exe",
                                                 "SPC-Console-1.0.0-Windows-x64-portable.zip"]}
            for sub, files in names.items():
                (src / sub).mkdir(parents=True)
                lines = []
                for i, f in enumerate(files):
                    data = f"{sub}-{i}".encode()
                    (src / sub / f).write_bytes(data)
                    lines.append(f"{hashlib.sha256(data).hexdigest()}  {f}")
                (src / sub / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
            files = RT.collect(src, dest, RT.REQUIRED_PATTERNS)
            self.assertEqual(len(files), 4)
            sums = RT._read_sums(dest / "SHA256SUMS.txt")
            self.assertEqual(sorted(sums), sorted(f for fs in names.values() for f in fs))
            for name, h in sums.items():
                self.assertEqual(hashlib.sha256((dest / name).read_bytes()).hexdigest(), h)
            # 构建时记下的校验和对不上 → 停下
            (src / "SPC-Console-Windows-x64" / "SPC-Console-1.0.0-Windows-x64-Setup.exe").write_bytes(b"tampered")
            with self.assertRaises(SystemExit):
                RT.collect(src, Path(d) / "r2", RT.REQUIRED_PATTERNS)
            # 缺一个平台 → 停下
            shutil.rmtree(src / "SPC-Console-Windows-x64")
            with self.assertRaises(SystemExit):
                RT.collect(src, Path(d) / "r3", RT.REQUIRED_PATTERNS)
            self.assertEqual(len(RT.collect(src, Path(d) / "r4", None)), 2)

    def test_cli(self):
        import sys
        r = subprocess.run([sys.executable, str(REPO / "desktop" / "release_tools.py"), "version"],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.stdout.strip(), spc_lab.__version__, r.stderr)
        r = subprocess.run([sys.executable, str(REPO / "desktop" / "release_tools.py"), "check-tag", "v0.0.1"],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertNotEqual(r.returncode, 0)


class ReadmeAndManualTests(unittest.TestCase):
    def test_readme_first_screen_for_installer_users(self):
        text = read(REPO / "README.md")
        first = text[:text.index("## 能做什么")]
        for need in ("## 系统要求", "macOS 14", "Windows 10", "## 下载", "Releases", "Actions", "30 天", "登录",
                     "## 三步出第一个结果", "## 数据存在哪里", "~/.spc-lab", "我的数据集", "临时",
                     "“下载”文件夹", "## 隐私", "隐私与联网", "检查更新", "## 更新到新版本", "CHANGELOG.md"):
            self.assertIn(need, first, need)
        self.assertNotIn("ScientistTwo", text)
        self.assertNotIn("唯一入口", text)
        self.assertLess(len(text.splitlines()), 130)       # 长功能清单移到了 docs/功能一览.md
        self.assertTrue((REPO / "docs" / "功能一览.md").is_file())
        self.assertIn("## 从源码运行（开发者）", read(REPO / "docs" / "功能一览.md"))

    def test_no_manual_localhost_and_correct_persistence(self):
        js = read(STATIC / "help.js")
        faq = js[js.index("const HELP_FAQ"):js.index("};", js.index("const HELP_FAQ"))]
        manual = read(REPO / "docs" / "使用手册.md")
        for t in (faq, manual):
            self.assertNotRegex(t, r"手动打开\s*<?http://127\.0\.0\.1:8765")
            self.assertNotIn("关掉就没了。点右上角", t)
        self.assertNotIn("Open http://127.0.0.1:8765 yourself", faq)
        zh = faq[:faq.index("  en: [")]
        en = faq[faq.index("  en: ["):]
        for need in ("不要自己在浏览器里输入 127.0.0.1:8765", "请从启动程序打开", "我的数据集", "~/.spc-lab",
                     "“下载”文件夹", "已保存到", "我该用哪个页面", "更新到新版本"):
            self.assertIn(need, zh, need)
        for need in ("Do not type 127.0.0.1:8765", "My datasets", "Downloads folder", "Saved to:"):
            self.assertIn(need, en, need)
        self.assertEqual(len(re.findall(r'^    \["', zh, re.M)), len(re.findall(r'^    \["', en, re.M)))
        for need in ("### 安装包（推荐）", "Releases", "30 天", "一次性访问令牌", "“下载”文件夹", "#### 我该用哪个页面？",
                     "| 帮助 → 检查更新 |", "**导出的文件存到哪里了？**"):
            self.assertIn(need, manual, need)

    def test_changelog_and_build_doc(self):
        cl = read(REPO / "CHANGELOG.md")
        self.assertRegex(cl, r"(?m)^## \[" + re.escape(spc_lab.__version__) + r"\]")
        self.assertNotRegex(cl, r"(?im)^license|许可证：MIT")   # 许可证还没选，不能写
        build = read(REPO / "desktop" / "BUILD.md")
        self.assertIn("## 7. 发布新版本", build)
        self.assertIn("git tag v", build)
        self.assertIn("Publish release", build)
        self.assertFalse((REPO / "LICENSE").exists(), "许可证由仓库所有者选择，不能自动加")


class ProductFlowTests(unittest.TestCase):
    def test_sweep_add_to_report(self):
        rep = read(STATIC / "report.js")
        self.assertRegex(rep, r'swOut:\s*\{\s*label:\s*"ARL₀ 校准与偏移扫描",\s*api:\s*\["/api/sweep"\]\s*\}')
        m = re.search(r"function recordCall\(url, body\) \{\n\s*if \(!/(.+?)/\.test\(url\)\) return;", rep)
        self.assertIsNotNone(m)
        self.assertRegex("/api/sweep", m.group(1).replace("\\/", "/"))
        self.assertNotRegex("/api/sweepx", m.group(1).replace("\\/", "/"))
        sw = read(STATIC / "sweep.js")
        i_out, i_attach = sw.index('el("div", { id: "swOut" }'), sw.index('attachRepBar("swOut")')
        self.assertLess(i_out, i_attach)                 # 先建好结果区，再挂“＋ 加入报告”
        # 旧结果 / 计算中时不能加入：扫描页的结果区在 resultstate.js 的统一机制里
        self.assertRegex(read(STATIC / "resultstate.js"), r'key: "sweep", page: "sweep", out: "swOut"')
        self.assertIn("ResultState.canCollect(outId)", rep)

    def test_next_steps_point_to_real_buttons(self):
        js = read(STATIC / "common.js")
        body = js[js.index("const NEXT_STEPS = {"):js.index("const NEXT_KEY")]
        rep = read(STATIC / "report.js")
        targets = set(re.findall(r"^  (\w+Out): \{ label", rep, re.M))
        corpus = read(STATIC / "index.html") + "".join(read(f) for f in STATIC.glob("*.js"))
        steps = re.findall(r"\{ t: \"([^\"]+)\"[^\n]*\}", body)
        self.assertTrue(steps)
        self.assertNotIn('{ t: "加入报告"', body)            # 以前只是跳到报告页，并不会加入
        for line in re.findall(r"^    \{ t: .*\},$", body, re.M):
            if re.search(r't: "(把结果)?加入报告"', line):
                self.assertIn('act: "repbtn"', line, line)
            if 'act: "repbtn"' in line:
                out = re.search(r'out: "(\w+)"', line).group(1)
                self.assertIn(out, targets, line)               # 这个结果区上方确实有“＋ 加入报告”
                self.assertTrue(f'id="{out}"' in corpus or f'id: "{out}"' in corpus, out)
        page_of = re.findall(r"^  ([a-z]+): \[\n((?:    .*\n)+?)  \],", body, re.M)
        for page, block in page_of:
            for go in re.findall(r'go: "([a-z]+)"[^\n]*act: "repbtn"', block):
                self.assertEqual(go, page)                      # 指的是本页的按钮
        self.assertIn('step.act === "repbtn"', js)
        self.assertIn(".repbar:not(.alogbar) button", js)
        i18n = read(STATIC / "i18n.js")
        for zh in ("把结果加入报告", "这一页还没有结果：先算出结果，结果上方就会出现“＋ 加入报告”按钮。",
                   "结果是旧的或正在计算：先重算，再加入报告。"):
            self.assertIn(f'"{zh}":', i18n)

    def test_which_page_guide_present(self):
        help_js = read(STATIC / "help.js")
        self.assertIn('const ARL_GUIDE_PAGES = ["sim", "sweep", "cmp"];', help_js)
        self.assertIn('const arl = arlGuideBox("", true);\n  arl.open = false;\n  more.appendChild(arl);', help_js)   # 教程页也有，平时收起
        self.assertIn("arlGuideInit();", help_js[help_js.index("function helpInit"):])
        html = read(STATIC / "index.html")
        for p in ("sim", "sweep", "cmp"):
            sec = html[html.index(f'id="tab-{p}"'):]
            self.assertTrue(sec[:600].count('class="pagehead"'), p)
        self.assertIn("details.arlguide", read(STATIC / "console.css"))

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_guide_content_and_injection_in_node(self):
        harness = r"""
const path = process.argv[2];
class FakeEl {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.attrs = {}; this.parent = null; this._text = ""; this.open = false; this.listeners = {}; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "class") this.className = String(v); if (k === "id") this.id = String(v); }
  set textContent(t) { this._text = String(t); this.children = []; }
  get textContent() { return this._text + this.children.map(c => c.textContent).join(""); }
  appendChild(c) { c.parent = this; this.children.push(c); return c; }
  append(...cs) { cs.forEach(c => this.appendChild(typeof c === "string" ? Object.assign(new FakeEl("#text"), { _text: c }) : c)); }
  prepend(c) { c.parent = this; this.children.unshift(c); }
  after(c) { const p = this.parent, i = p.children.indexOf(this); c.parent = p; p.children.splice(i + 1, 0, c); }
  remove() { const p = this.parent; if (p) p.children.splice(p.children.indexOf(this), 1); }
  addEventListener(k, f) { this.listeners[k] = f; }
  hasClass(c) { return (this.className || "").split(/\s+/).includes(c); }
  querySelector(sel) {
    const m = /^:scope > (\w+)?\.([\w-]+)$/.exec(sel);
    return this.children.find(c => c.hasClass && c.hasClass(m[2]) && (!m[1] || c.tagName === m[1].toUpperCase())) || null;
  }
}
const REG = {};
for (const p of ["sim", "sweep", "cmp"]) { const s = new FakeEl("section"); s.id = "tab-" + p; const h = new FakeEl("div"); h.setAttribute("class", "pagehead"); s.appendChild(h); s.appendChild(new FakeEl("div")); REG["tab-" + p] = s; }
global.document = { createElement: t => new FakeEl(t), addEventListener() {} };
global.$ = id => REG[id] || null;
global.el = (tag, attrs = {}, text) => { const e = new FakeEl(tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); if (text !== undefined) e.textContent = text; return e; };
global.LANG = "zh"; global.lsGet = (k, d) => d; global.lsSet = () => {};
global.PAGE_TITLES = {};
const H = require(path);
const ARL_PAGE_GUIDE = H.ARL_PAGE_GUIDE;
const src = require("fs").readFileSync(path, "utf8");
eval(src.slice(src.indexOf("const ARL_GUIDE_KEY"), src.indexOf("// ---------------------------------------------------------------- 每个模块的入门引导")));
arlGuideInit(); arlGuideInit();          // 第二次（切换语言）不重复插入
const out = {};
for (const p of ["sim", "sweep", "cmp"]) {
  const s = REG["tab-" + p];
  const boxes = s.children.filter(c => c.tagName === "DETAILS");
  out[p] = { count: boxes.length, afterHead: s.children[s.children.findIndex(c => c.hasClass && c.hasClass("pagehead")) + 1] === boxes[0], open: boxes[0].open,
             here: boxes[0].textContent.includes("当前页"), noi18n: "data-noi18n" in boxes[0].attrs };
}
LANG = "en"; arlGuideInit();
out.en = REG["tab-sweep"].children.filter(c => c.tagName === "DETAILS")[0].textContent.includes("Which page should I use?");
const help = arlGuideBox("", true);
out.helpOpen = help.open;
out.guide = H.ARL_PAGE_GUIDE;
console.log(JSON.stringify(out));
"""
        with tempfile.TemporaryDirectory() as d:
            hf = Path(d) / "h.js"
            hf.write_text(harness, encoding="utf-8")
            r = subprocess.run(["node", str(hf), str(STATIC / "help.js")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        res = json.loads(r.stdout.strip().splitlines()[-1])
        for p in ("sim", "sweep", "cmp"):
            self.assertEqual(res[p]["count"], 1, p)
            self.assertTrue(res[p]["afterHead"], p)
            self.assertFalse(res[p]["open"], p)          # 页面上默认收起
            self.assertTrue(res[p]["here"], p)
            self.assertTrue(res[p]["noi18n"], p)
        self.assertTrue(res["en"])
        self.assertTrue(res["helpOpen"])
        g = res["guide"]
        for lang in ("zh", "en"):
            self.assertEqual([r["page"] for r in g[lang]["rows"]], ["sim", "sweep", "cmp"])
        zh = {r["page"]: r for r in g["zh"]["rows"]}
        self.assertIn("估计参数", zh["sim"]["params"])
        self.assertIn("论文初稿", zh["sweep"]["out"])
        self.assertIn("定位", zh["cmp"]["what"])


if __name__ == "__main__":
    unittest.main()
