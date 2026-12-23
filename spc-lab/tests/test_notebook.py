"""研究笔记本：保存 / 列出 / 删除、输入检查、研究方案版本与冻结、逐次记录审计、文献导入与导出、接口注册、页面接入，
以及旧“科研工作台”入口已经全部移除。每个测试用临时的 SPC_LAB_HOME，不碰你电脑上的真实笔记本。"""
import base64
import http.client
import io
import json
import os
import re
import shutil
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

try:
    import numpy  # noqa: F401  服务器模块需要 numpy
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

from spc_lab.studio import notebook as nb
from spc_lab.studio.api import InputError

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "spc_lab" / "studio" / "static"


class TempHome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": self.tmp})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


class NotebookStoreTests(TempHome):
    def test_empty_notebook_and_file_location(self):
        r = nb.list_api({})
        self.assertEqual(r["entries"], [])
        self.assertEqual(r["file"], str(Path(self.tmp) / "notebook.json"))
        self.assertEqual([s["name"] for s in r["project"]["stages"]], nb.STAGES)
        self.assertFalse((Path(self.tmp) / "notebook.json").exists())   # 只读不建文件

    def test_save_list_delete_roundtrip(self):
        p = nb.save_api({"entry": {"kind": "paper", "title": "A CUSUM paper", "author": "Page, E", "year": 1954,
                                   "status": "阅读中"}})["entry"]
        n = nb.save_api({"entry": {"kind": "note", "title": "第 3 节", "sections": {"研究问题": "小偏移"}}})["entry"]
        t = nb.save_api({"entry": {"kind": "task", "text": "补 AR(1) 场景", "stage": "数值模拟"}})["entry"]
        lg = nb.save_api({"entry": {"kind": "log", "title": "EWMA 对比", "date": "2026-12-14", "seed": "7"}})["entry"]
        self.assertTrue((Path(self.tmp) / "notebook.json").is_file())
        r = nb.list_api({})
        self.assertEqual(r["counts"], {"plan": 0, "paper": 1, "note": 1, "log": 1, "task": 1})
        self.assertEqual(nb.list_api({"kind": "paper"})["entries"][0]["year"], 1954)
        self.assertEqual(nb.list_api({"kind": "note"})["entries"][0]["sections"]["研究问题"], "小偏移")
        self.assertEqual(nb.list_api({"kind": "note"})["entries"][0]["sections"]["结论"], "")
        # 修改：保留编号和创建时间
        p2 = nb.save_api({"entry": {**p, "status": "已阅读"}})["entry"]
        self.assertEqual((p2["id"], p2["created"], p2["status"]), (p["id"], p["created"], "已阅读"))
        self.assertEqual(nb.list_api({})["counts"]["paper"], 1)
        # 删除单条、批量
        self.assertEqual(nb.delete_api({"id": n["id"]})["removed"], 1)
        self.assertEqual(nb.delete_api({"ids": [t["id"], lg["id"]]})["removed"], 2)
        self.assertEqual([e["id"] for e in nb.list_api({})["entries"]], [p["id"]])
        with self.assertRaises(InputError):
            nb.delete_api({"id": n["id"]})
        # 换一个 SPC_LAB_HOME 就是另一本空笔记本
        with mock.patch.dict(os.environ, {"SPC_LAB_HOME": os.path.join(self.tmp, "other")}):
            self.assertEqual(nb.list_api({})["entries"], [])

    def test_validation_messages(self):
        bad = [
            {"entry": {"kind": "paper", "title": ""}},
            {"entry": {"kind": "paper", "title": "x" * 501}},
            {"entry": {"kind": "paper", "title": "ok", "year": 3000}},
            {"entry": {"kind": "paper", "title": "ok", "status": "读完了"}},
            {"entry": {"kind": "paper", "title": ["not", "text"]}},
            {"entry": {"kind": "task", "text": "ok", "stage": "别的阶段"}},
            {"entry": {"kind": "log", "title": "ok", "date": "14/12/2026"}},
            {"entry": {"kind": "note", "title": "ok", "sections": "不是对象"}},
            {"entry": {"kind": "note", "title": "ok", "sections": {"研究问题": "y" * 16001}}},
            {"entry": {"kind": "virus", "title": "ok"}},
            {"entry": {"kind": "paper", "title": "ok", "id": "paper-1-abc"}},   # 修改不存在的条目
            {},
        ]
        for req in bad:
            with self.assertRaises(InputError, msg=req) as cm:
                nb.save_api(req)
            self.assertRegex(str(cm.exception), r"[一-鿿]")   # 中文提示
        self.assertEqual(nb.list_api({})["entries"], [])
        # 不能改变类型
        e = nb.save_api({"entry": {"kind": "task", "text": "a"}})["entry"]
        with self.assertRaises(InputError):
            nb.save_api({"entry": {"id": e["id"], "kind": "paper", "title": "b"}})

    def test_corrupt_file_is_reported_not_overwritten(self):
        f = Path(self.tmp) / "notebook.json"
        f.write_text("{not json", "utf-8")
        with self.assertRaises(InputError) as cm:
            nb.list_api({})
        self.assertIn("损坏", str(cm.exception))
        with self.assertRaises(InputError):
            nb.save_api({"entry": {"kind": "task", "text": "a"}})
        self.assertEqual(f.read_text("utf-8"), "{not json")

    def test_project_progress(self):
        stages = [{"name": s, "progress": 20 * i} for i, s in enumerate(nb.STAGES)]
        r = nb.project_api({"name": "可解释 SPC", "stages": stages})
        self.assertEqual(nb.list_api({})["project"], r["project"])
        for bad in ({"name": "", "stages": stages}, {"name": "x", "stages": stages[:3]},
                    {"name": "x", "stages": [{**stages[0], "progress": 101}] + stages[1:]}):
            with self.assertRaises(InputError):
                nb.project_api(bad)


class PlanTests(TempHome):
    def test_template_routes(self):
        self.assertEqual(nb.template_api({"topic": "因果森林在SPC中的应用"})["entry"]["plan_kind"], "causal")
        g = nb.template_api({"topic": "自相关过程的 EWMA"})["entry"]
        self.assertEqual(g["plan_kind"], "general")
        self.assertIn("ARL₀=370", g["content"]["design"])
        self.assertEqual(set(g["content"]), set(nb.PLAN_FIELDS))
        self.assertTrue(all(g["content"].values()))
        with self.assertRaises(InputError):
            nb.template_api({"topic": ""})
        with self.assertRaises(InputError):
            nb.template_api({"topic": "x", "plan_kind": "magic"})

    def test_versions_freeze_and_runs(self):
        t = nb.template_api({"topic": "小偏移监测"})["entry"]
        p = nb.save_api({"entry": t})["entry"]
        self.assertEqual((p["version"], p["frozen"]), (1, False))
        self.assertEqual(len(p["issues"]), len(nb.SPEC_LABELS) + len(nb.CHECKS))
        # 未齐全不能冻结
        r = nb.freeze_api({"id": p["id"]})
        self.assertFalse(r["frozen"])
        self.assertTrue(any("待人工核对" in i for i in r["issues"]))
        # 内容改动 → 新版本，旧版本进历史
        full = nb.get_api({"id": p["id"]})["entry"]
        full["spec"] = {k: "已填" for k in nb.SPEC_LABELS}
        full["checked"] = {k: True for k in nb.CHECK_KEYS}
        p2 = nb.save_api({"entry": full, "reason": "补齐规格"})["entry"]
        self.assertEqual((p2["version"], p2["version_count"], p2["issues"]), (2, 1, []))
        hist = nb.get_api({"id": p["id"]})["entry"]["versions"]
        self.assertEqual(hist[0]["version"], 1)
        # 冻结；只改顺序不变的保存不会升版本，改内容会解除冻结
        self.assertTrue(nb.freeze_api({"id": p["id"]})["frozen"])
        same = nb.get_api({"id": p["id"]})["entry"]
        self.assertEqual(nb.save_api({"entry": same})["entry"]["version"], 2)
        self.assertTrue(nb.get_api({"id": p["id"]})["entry"]["frozen"])
        same["content"]["question"] = "改过的问题"
        p3 = nb.save_api({"entry": same, "reason": "改问题"})["entry"]
        self.assertEqual((p3["version"], p3["frozen"]), (3, False))
        # 逐次运行记录审计
        runs = ([{"method": "EWMA", "scenario": "δ=0.5", "state": "OC", "run_length": r, "event": r < 100,
                  "horizon": 100, "tau": 10} for r in (5, 20, 30, 100)]
                + [{"method": "EWMA", "scenario": "IC", "state": "IC", "run_length": r, "event": True, "horizon": 500}
                   for r in (100, 300)])
        a = nb.runs_api({"id": p["id"], "data": {"schema": "spc-runs/1", "planId": p["id"], "planVersion": 3,
                                                 "codeVersion": "abc", "environment": "py", "runs": runs}})["audit"]
        oc, ic = a["summary"]
        self.assertEqual(oc["n"], 4)
        self.assertAlmostEqual(oc["restricted_mean"], 38.75)
        self.assertAlmostEqual(oc["censored"], 0.25)
        self.assertAlmostEqual(oc["prechange_false_alarm"], 0.25)
        self.assertAlmostEqual(oc["restricted_ced"], (11 + 21 + 91) / 3)
        self.assertAlmostEqual(ic["restricted_mean"], 200)
        self.assertEqual(a["note"], "")
        self.assertEqual(len(nb.get_api({"id": p["id"]})["entry"]["runs"]), 1)
        md = nb.markdown_api({"id": p["id"]})["text"]
        self.assertIn("逐次运行记录审计", md)
        self.assertIn("改过的问题", md)

    def test_run_audit_rejects_bad_records(self):
        ok = {"method": "m", "scenario": "s", "state": "IC", "run_length": 5, "event": True, "horizon": 10}
        for rows in ([], "x", [{**ok, "state": "XX"}], [{**ok, "run_length": 11}],
                     [{**ok, "event": False, "run_length": 5}], [{**ok, "state": "OC"}],
                     [ok, {**ok, "horizon": 20}]):
            with self.assertRaises(InputError, msg=rows):
                nb.audit_runs(rows)
        p = nb.save_api({"entry": nb.template_api({"topic": "t"})["entry"]})["entry"]
        with self.assertRaises(InputError):
            nb.runs_api({"id": p["id"], "data": {"schema": "other"}})
        with self.assertRaises(InputError):
            nb.runs_api({"id": p["id"], "data": {"schema": "spc-runs/1", "runs": [ok]}})   # 缺代码版本和环境


class LiteratureTests(TempHome):
    RIS = "TY  - JOUR\nTI  - Continuous inspection schemes\nAU  - Page, E. S.\nPY  - 1954\nJO  - Biometrika\nDO  - 10.1093/biomet/41.1-2.100\nKW  - CUSUM\nER  - \n"
    BIB = "@article{roberts1959, title={Control chart tests based on {G}eometric moving averages}, author={Roberts, S. W.}, year={1959}, journal={Technometrics}}"
    CSL = json.dumps([{"title": "Continuous inspection schemes", "DOI": "10.1093/BIOMET/41.1-2.100",
                       "author": [{"family": "Page", "given": "E. S."}], "abstract": "CUSUM 的原始论文"}])

    def test_import_formats_and_dedupe(self):
        r = nb.import_refs_api({"text": self.RIS})
        self.assertEqual((r["format"], r["added"]), ("ris", 1))
        r = nb.import_refs_api({"text": self.BIB})
        self.assertEqual((r["format"], r["added"]), ("bibtex", 1))
        # 同一 DOI（大小写不同）只补全，不新增，也不覆盖阅读笔记
        papers = nb.list_api({"kind": "paper"})["entries"]
        page = next(p for p in papers if "Continuous" in p["title"])
        nb.save_api({"entry": {**page, "method": "我的笔记"}})
        r = nb.import_refs_api({"text": self.CSL})
        self.assertEqual((r["format"], r["added"], r["updated"]), ("csl", 0, 1))
        page = next(p for p in nb.list_api({"kind": "paper"})["entries"] if "Continuous" in p["title"])
        self.assertEqual((page["method"], page["abstract"], page["year"]), ("我的笔记", "CUSUM 的原始论文", 1954))
        rob = next(p for p in nb.list_api({"kind": "paper"})["entries"] if "Geometric" in p["title"])
        self.assertEqual((rob["year"], rob["venue"], rob["source"]), (1959, "Technometrics", "文件导入"))
        for bad in ("", "随便写的文字", "[]"):
            with self.assertRaises(InputError):
                nb.import_refs_api({"text": bad})
        bib = nb.bibtex_api({})["text"]
        self.assertIn("@article{page1954", bib)
        self.assertIn("roberts1959", bib)

    def test_zotero_local_api(self):
        items = [{"key": "ABCD1234", "data": {"itemType": "journalArticle", "title": "Zotero paper", "date": "2024-03",
                                             "creators": [{"firstName": "A", "lastName": "Li"}], "DOI": "10.1/z",
                                             "tags": [{"tag": "SPC"}]}},
                 {"key": "NOTE0001", "data": {"itemType": "note", "title": ""}}]
        calls = []

        def fake(route):
            calls.append(route)
            if route.startswith("collections?"):
                return [{"key": "COLL0001", "data": {"name": "SPC 文献"}}]
            return items if "start=0" in route else []
        with mock.patch.object(nb, "_zotero_get", side_effect=fake):
            self.assertEqual(nb.zotero_api({"action": "collections"})["collections"][0]["name"], "SPC 文献")
            r = nb.zotero_api({"action": "import", "collection": "COLL0001"})
            self.assertEqual((r["found"], r["added"]), (1, 1))
            self.assertTrue(calls[-1].startswith("collections/COLL0001/items/top"))
            self.assertEqual(nb.zotero_api({"action": "import"})["added"], 0)    # 第二次按条目键去重
        p = nb.list_api({"kind": "paper"})["entries"][0]
        self.assertEqual((p["zotero_key"], p["year"], p["author"], p["source"]), ("ABCD1234", 2024, "A Li", "Zotero"))
        self.assertIn("zotero://select/library/items/ABCD1234", nb.markdown_api({"id": p["id"]})["text"])
        with self.assertRaises(InputError):
            nb.zotero_api({"action": "import", "collection": "../etc"})
        with self.assertRaises(InputError):
            nb.zotero_api({"action": "delete"})

    def test_zotero_not_running_gives_chinese_hint(self):
        with mock.patch.object(nb.urllib.request, "urlopen", side_effect=nb.urllib.error.URLError("refused")):
            with self.assertRaises(InputError) as cm:
                nb.zotero_api({"action": "collections"})
        self.assertIn("Zotero", str(cm.exception))


class ExportTests(TempHome):
    def fill(self):
        nb.save_api({"entry": {"kind": "paper", "title": "P/1: a?b", "author": "X"}})
        nb.save_api({"entry": {"kind": "note", "title": "引言"}})
        nb.save_api({"entry": {"kind": "task", "text": "写引言"}})

    def test_markdown_zip_and_backup_roundtrip(self):
        self.fill()
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(nb.markdown_api({})["base64"])))
        names = z.namelist()
        self.assertIn("待办/待办清单.md", names)
        self.assertTrue(any(n.startswith("文献阅读/") and "/" not in n[5:] for n in names))
        self.assertTrue(all(not re.search(r'[\\:*?"<>|]', n) for n in names))
        backup = nb.export_api({})["data"]
        nb.delete_api({"ids": [e["id"] for e in nb.list_api({})["entries"]]})
        r = nb.import_api({"data": backup})
        self.assertEqual((r["imported"], r["total"]), (3, 3))
        r = nb.import_api({"data": backup, "mode": "merge"})           # 同编号不重复
        self.assertEqual(r["total"], 3)
        bad = {**backup, "entries": backup["entries"] + [{"kind": "paper", "id": "x", "title": ""}]}
        self.assertEqual(nb.import_api({"data": bad, "mode": "replace"})["skipped"], 1)
        for wrong in ({"data": {"format": "other"}}, {"data": backup, "mode": "overwrite"},
                      {"data": {**backup, "version": 99}}):
            with self.assertRaises(InputError):
                nb.import_api(wrong)

    def test_checklist_tasks(self):
        self.assertEqual(nb.tasks_from_checklist_api({})["added"], len(nb.REVISION_CHECKLIST))
        self.assertEqual(nb.tasks_from_checklist_api({})["added"], 0)

    def test_obsidian_writes_only_own_files(self):
        self.fill()
        vault = Path(self.tmp) / "vault"
        vault.mkdir()
        r = nb.obsidian_api({"vault": str(vault), "folder": "SPC"})
        self.assertEqual(r["written"], 2)                            # 待办不写成单独文件
        note = vault / "SPC" / "论文写作" / "引言.md"
        self.assertTrue(note.is_file())
        mine = vault / "SPC" / "文献阅读" / "P 1 a b.md"
        mine.write_text("我自己的笔记", "utf-8")                      # 同名但不是本程序写的
        r = nb.obsidian_api({"vault": str(vault), "folder": "SPC"})
        self.assertEqual((r["written"], r["unchanged"], r["skipped_count"]), (0, 1, 1))   # 自己写过且没变的不重写
        self.assertEqual(mine.read_text("utf-8"), "我自己的笔记")
        for bad in ({"vault": "relative/path"}, {"vault": str(vault / "missing")},
                    {"vault": str(vault), "folder": "../out"}, {"vault": str(vault), "folder": ".obsidian"}):
            with self.assertRaises(InputError, msg=bad):
                nb.obsidian_api(bad)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class NotebookServerTests(TempHome):
    @classmethod
    def setUpClass(cls):
        from spc_lab.studio.server import make_server
        cls.srv = make_server(0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def request(self, path, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        data = json.dumps(body).encode()
        conn.request("POST", path, body=data, headers={"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = conn.getresponse()
        out = r.status, json.loads(r.read())
        conn.close()
        return out

    def test_routes_registered(self):
        from spc_lab.studio import server
        for name in ("list", "save", "delete", "get", "template", "freeze", "runs", "import_refs", "zotero",
                     "markdown", "bibtex", "obsidian", "export", "import", "project", "checklist"):
            self.assertIn(f"/api/notebook/{name}", server.ROUTES)
        self.assertNotIn("/api/workbench/open", server.ROUTES)
        self.assertGreater(server.BIG_BODY["/api/notebook/save"], server.MAX_BODY)

    def test_http_roundtrip(self):
        st, r = self.request("/api/notebook/save", {"entry": {"kind": "task", "text": "经 HTTP 保存"}})
        self.assertEqual(st, 200, r)
        st, lst = self.request("/api/notebook/list", {})
        self.assertEqual([e["text"] for e in lst["entries"]], ["经 HTTP 保存"])
        st, err = self.request("/api/notebook/save", {"entry": {"kind": "task", "text": ""}})
        self.assertEqual(st, 400)
        self.assertIn("待办内容", err["error"])
        # 长方案（超过普通的 64 KB 上限）也能保存
        t = nb.template_api({"topic": "长方案"})["entry"]
        t["content"]["design"] = "设计" * 7000
        st, r = self.request("/api/notebook/save", {"entry": t})
        self.assertEqual(st, 200, r)
        st, r = self.request("/api/notebook/delete", {"id": lst["entries"][0]["id"]})
        self.assertEqual((st, r["removed"]), (200, 1))


class PageWiringTests(unittest.TestCase):
    def setUp(self):
        self.html = (STATIC / "index.html").read_text("utf-8")

    def test_notebook_section_and_scripts(self):
        self.assertIn('<section class="tab hidden" id="tab-notebook">', self.html)
        self.assertIn('id="notebookBox"', self.html)
        self.assertIn('data-tab="notebook"', self.html)
        self.assertIn('<script src="/static/notebook.js"></script>', self.html)
        boot = (STATIC / "boot.js").read_text("utf-8")      # 启动顺序在 boot.js（index.html 不再有内嵌脚本）
        loop = re.search(r'for \(const name of \[([^\]]*)\]', boot).group(1)
        self.assertIn('"notebookInit"', loop)
        self.assertLess(loop.index("notebookInit"), loop.index("initTabs"))   # 先挂好监听再切页
        self.assertIn('notebook: "研究笔记本"', (STATIC / "common.js").read_text("utf-8"))
        js = (STATIC / "notebook.js").read_text("utf-8")
        self.assertIn("window.notebookInit", js)
        self.assertIn('go: "notebook"', (STATIC / "home.js").read_text("utf-8"))
        i18n = (STATIC / "i18n.js").read_text("utf-8")
        for s in ("研究笔记本", "研究方案", "文献卡片", "检查并冻结规格", "从本机 Zotero 读取"):
            self.assertIn(f'"{s}":', i18n, s)

    def test_no_workbench_left(self):
        for rel in ("spc_lab/studio/server.py", "spc_lab/studio/static/index.html", "spc_lab/studio/static/home.js"):
            text = (ROOT / rel).read_text("utf-8")
            self.assertNotRegex(text, r"(?i)workbench|科研工作台|研习台", rel)
        i18n = (STATIC / "i18n.js").read_text("utf-8")
        self.assertNotIn('"科研工作台"', i18n)
        self.assertNotIn("正在打开科研工作台", i18n)
        self.assertFalse((ROOT / "spc_lab" / "studio" / "workbench.py").exists())
        self.assertFalse((ROOT.parent / "workbench").exists())
        self.assertFalse((ROOT.parent / "scripts" / "update_workbench.sh").exists())


if __name__ == "__main__":
    unittest.main()
