"""项目压缩包里的复现脚本只重放纯计算（全面检查报告 2.1 第 2 条）。

项目文件里记录的计算（calls）可能来自别人发来的项目：脚本不能借它导入插件、写文件、桌面保存、调用 AI 或改设置；
用 Python 代码写的统计量默认不登记，只有导出时用户确认过（allow_code）或运行时加 --allow-code 才登记。
"""
import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from spc_lab.studio import projectx as X
from spc_lab.studio import report, server

LAB = Path(__file__).resolve().parents[1]

DANGEROUS = ["/api/plugins/import", "/api/plugins/reload", "/api/desktop/save", "/api/desktop/open_html", "/api/ai/chat",
             "/api/ai/config", "/api/ai/configure", "/api/update/check", "/api/update/settings", "/api/library/delete",
             "/api/library/save", "/api/data/load_public", "/api/data/delete", "/api/data/export", "/api/project/zip",
             "/api/project/restore_extras", "/api/method/save", "/api/method/delete", "/api/knowledge/zotero",
             "/api/paper/litcheck", "/api/profile/save", "/api/case/run", "/api/notebook/save", "/api/jobs/start"]


class ReplayAllowListTests(unittest.TestCase):
    def test_allow_list_is_explicit_and_pure(self):
        self.assertIsInstance(X.REPLAY_ALLOW, frozenset)
        for url in X.REPLAY_ALLOW:
            self.assertIn(url, server.ROUTES, url)
        for url in DANGEROUS:
            self.assertFalse(X.replay_allowed(url), url)
        for url in X.REPLAY_ALLOW:
            self.assertRegex(url, r"^/api/(path|arl|arl_estimated|compare|diagram|optimize|stats/\w+)$")
        self.assertFalse(X.replay_allowed(None))
        self.assertFalse(X.replay_allowed(["/api/arl"]))

    def test_plan_and_code_names(self):
        plan = X.replay_plan({"/api/stats/chart": {"request": {}}, "/api/plugins/import": {"request": {}},
                              "/api/arl": "不是字典"})
        self.assertEqual(plan, {"run": ["/api/stats/chart"], "skip": ["/api/arl", "/api/plugins/import"]})
        self.assertEqual(X.replay_plan("x"), {"run": [], "skip": []})
        names = X.code_method_names([{"name": "公式", "kind": "formula"}, {"name": "代码", "kind": "code"}, "x"])
        self.assertEqual(names, ["代码"])

    def _script(self, **kw):
        r = X.build_zip({"project": {"format": "spc-lab-project"}, "lang": "zh", **kw})
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
        return z.read("code/reproduce.py").decode("utf-8"), z.read("README.md").decode("utf-8")

    def test_zip_script_defaults_to_no_code(self):
        src, readme = self._script()
        self.assertIn("ALLOW_CODE_DEFAULT = False", src)
        self.assertNotIn("allow_code=True", src)
        self.assertIn("--allow-code", src)
        self.assertIn("url not in allow", src)
        self.assertIn("--allow-code", readme)
        compile(src, "<reproduce>", "exec")
        self.assertIn("ALLOW_CODE_DEFAULT = True", self._script(allow_code=True)[0])
        self.assertIn("ALLOW_CODE_DEFAULT = False", self._script(allow_code="yes")[0])   # 只认真正的 true

    def test_ui_confirms_before_letting_script_run_code(self):
        js = (LAB / "spc_lab" / "studio" / "static" / "projectx.js").read_text("utf-8")
        i = js.index("async function pxZip(")
        body = js[i:js.index("\n}\n", i)]
        self.assertIn('m.kind === "code"', body)
        self.assertIn("confirm(", body)
        self.assertIn("allow_code: allowCode", body)


class ReproduceScriptRunTests(unittest.TestCase):
    """真的运行一遍导出的复现脚本：危险接口一律跳过，代码统计量默认不登记。"""

    def test_script_skips_unsafe_calls_and_code_methods(self):
        proj = {
            "format": report.PROJECT_FORMAT, "version": report.PROJECT_VERSION,
            "datasets": [{"id": "d_old", "name": "演示", "source": "imported",
                          "columns": [{"name": "x", "kind": "number", "values": [9.9, 10.1, 10.0, 9.8, 10.2, 10.05, 9.95, 10.1]}]}],
            "extras": {"methods": [{"id": "custom_evil", "name": "坏统计量", "kind": "code",
                                    "code": "import os\nos.system('echo pwned')\n"}]},
            "calls": {
                "/api/plugins/import": {"request": {"name": "x", "data_b64": "UEsFBgAAAAAAAAAAAAAAAAAAAAAAAA=="}},
                "/api/desktop/save": {"request": {"filename": "a.txt", "data_b64": "YQ=="}},
                "/api/update/settings": {"request": {"enabled": True}},
                "/api/stats/normality": {"request": {"dataset": "d_old", "column": "x"}},
            },
        }
        r = X.build_zip({"project": proj, "lang": "zh"})
        with tempfile.TemporaryDirectory() as tmp:
            zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"]))).extractall(tmp)
            (Path(tmp) / "project.spcproj.json").write_text(json.dumps(proj, ensure_ascii=False), "utf-8")
            env = {k: v for k, v in os.environ.items() if not k.startswith("SPC_LAB")}
            env.update(PYTHONPATH=str(LAB), OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", HOME=tmp)
            out = subprocess.run([sys.executable, "code/reproduce.py"], cwd=tmp, env=env, capture_output=True,
                                 text=True, timeout=240)
            self.assertEqual(out.returncode, 0, out.stderr)
            res = sorted(p.name for p in (Path(tmp) / "results").glob("*.json"))
            self.assertEqual(res, ["api_stats_normality.json"], out.stdout)
            for url in ("/api/plugins/import", "/api/desktop/save", "/api/update/settings"):
                self.assertIn("跳过（不是纯计算功能，复现脚本不重放）： " + url, out.stdout)
            self.assertIn("坏统计量", out.stdout)
            self.assertIn("--allow-code", out.stdout)
            self.assertNotIn("pwned", out.stdout)
            home = Path(tmp) / ".spc-lab-home"
            saved = list(home.rglob("custom_*.json")) if home.exists() else []
            self.assertEqual(saved, [])                       # 代码写的统计量没有登记
            self.assertFalse((home / "plugins").exists() and any((home / "plugins").iterdir()))
            self.assertFalse((home / "update.json").exists())


if __name__ == "__main__":
    unittest.main()
