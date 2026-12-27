"""12-21 修复轮新增的界面文字都有英文：在 node 里加载真实的 i18n.js，用 tr() 逐条核对；
另对数据页、我的数据集、知识库三个文件扫描中文字面量，确认没有漏翻（中英文写在一起的和拼接片段除外）。"""
import json
import re
import shutil
import subprocess
import unittest

from test_panels import FAKE_DOM, STATIC

HAVE_NODE = bool(shutil.which("node"))
MUST = [
    "已导入，但还没保存：关掉控制台会丢失。", "保存到我的数据集", "已自动保存到“我的数据集”", "自动保存没成功：",
    "导入后自动保存到“我的数据集”（只新建，不覆盖已保存的数据）", "份数据集还没保存到“我的数据集”，关掉控制台会丢失。",
    "将要使用的生成参数", "生成参数", "独立同分布、正态、单变量", "沿用“单条路径与 ARL”页的过程", "沿用“单条路径与 ARL”页的故障",
    "δ（偏移大小，单位 σ）", "从第几行开始（τ）",
    "名称里写着“基线/在控/无故障”，但这份数据带故障。请改名称，或把故障改成“无故障”。",
    "相对容差（% 目标）", "请填正的目标 ARL₀ 和相对容差。",
    "精度缺省为“标准”。快速精度每图只有几千次运行，ARL₀ = 370 时 SE 约 6–12，通过带会放宽到 ±3·SE；单变量独立同分布过程可改用马尔可夫链校准（数值解，没有抽样误差）。",
    "标为测试/排除", "取消“测试/排除”", "测试/排除", "各取值的支持：", "不进汇总、提炼的规则、元学习器先验和问答",
    "这张卡片标为“测试/排除”：不进汇总、提炼的规则、元学习器先验和问答。卡片内容没有改动。",
    "AARL 调整", "GICP 调整", "代入法", "模拟途径", "精确途径", "逐份循环", "（无故障）", "（带故障，参数见上）",
    "目标 ARL₀ / 自助法估计的在控 ARL₀ ± 蒙特卡洛标准误（不含尾部模型与 h 选择的不确定性）",
]
BAND = ("通过判据：|ARL₀ − 目标| ≤ max(5% × 目标, 3 × SE)。目标 370 时通过带至少 ±18.5；SE 是独立验证的蒙特卡洛标准误，"
        "精度越低 SE 越大，通过带也跟着放宽到 ±3·SE（结果表里写出每张图实际的通过带）。“单条路径与 ARL”页用同一判据。")


@unittest.skipUnless(HAVE_NODE, "需要 node")
class NewStringsTranslatedTests(unittest.TestCase):
    def test_tr_gives_english(self):
        scen = ("vm.runInThisContext(fs.readFileSync(dir + '/i18n.js', 'utf8'), { filename: 'i18n.js' });\n"
                "for (const f of ['data.js']) { try { vm.runInThisContext(fs.readFileSync(dir + '/' + f, 'utf8').split('if (typeof I18N_DICT')[1] ? 'if (typeof I18N_DICT' + fs.readFileSync(dir + '/' + f, 'utf8').split('if (typeof I18N_DICT')[1].split('});')[0] + '});' : '', { filename: f }); } catch (e) { console.error(e); } }\n"
                f"LANG = 'en'; const want = {json.dumps(MUST + [BAND], ensure_ascii=False)};\n"
                "console.log(JSON.stringify(want.map(s => [s, tr(s)])));")
        src = "process.argv.splice(1, 1);\n" + FAKE_DOM + scen
        r = subprocess.run(["node", "-", str(STATIC)], input=src, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        pairs = json.loads(r.stdout.strip().splitlines()[-1])
        untranslated = [zh for zh, en in pairs if re.search(r"[\u4e00-\u9fff]", en)]
        self.assertEqual(untranslated, [])
        self.assertIn("max(5% × target, 3 × SE)", pairs[-1][1])


class LiteralScanTests(unittest.TestCase):
    """data.js、library.js、knowledge.js 里给人看的中文字面量都在词典里（中英文并写的 T_( / tx( 和拼接片段除外）。"""
    FRAGMENTS = {" 还没有提炼规则。", "没找到仓库里的内置卡片文件夹。"}

    def test_no_untranslated_literals(self):
        keys = set()
        for f in STATIC.glob("*.js"):
            for m in re.finditer(r'"((?:[^"\\]|\\.)*)"\s*:\s*"', f.read_text(encoding="utf-8")):
                keys.add(m.group(1))
        missing = {}
        for fn in ("data.js", "library.js", "knowledge.js"):
            t = (STATIC / fn).read_text(encoding="utf-8")
            for m in re.finditer(r'"((?:[^"\\\n]|\\.)*)"', t):
                s = m.group(1)
                if not re.search(r"[\u4e00-\u9fff]", s) or s in keys or s in self.FRAGMENTS:
                    continue
                if t[m.end():m.end() + 3].lstrip().startswith(":"):
                    continue
                before = t[max(0, m.start() - 12):m.start()]
                if re.search(r"(?:\bT_|\btx|\bT)\(\s*$", before) or re.search(r"\bzh\s*:\s*$", before):
                    continue
                line = t[t.rfind("\n", 0, m.start()) + 1:t.find("\n", m.end())]
                if line.strip().startswith("//"):
                    continue
                missing.setdefault(fn, []).append(s)
        self.assertEqual(missing, {})


if __name__ == "__main__":
    unittest.main()
