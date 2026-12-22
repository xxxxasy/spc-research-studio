"""文献知识库的外部连接（refimport.py / refimport.js）：BibTeX·RIS·CSL JSON、Zotero 网页接口、Obsidian。
每个测试用临时的 SPC_LAB_HOME；Zotero 接口用假的 urlopen，不联网。"""
import email.message
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from spc_lab.studio import knowledge as K, refimport as R, server
from spc_lab.studio.api import InputError

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"

BIB = r"""
@article{smith2020mewma,
  title = {A {Residual} {MEWMA} Chart for Autocorrelated Data},
  author = {Smith, John and M{\"u}ller, Anna},
  journal = {Journal of Quality Technology},
  year = {2020},
  doi = {10.1080/00224065.2020.1234567},
  abstract = {We propose a residual MEWMA chart and compare it with Hotelling T2. ARL0 = 370.},
  keywords = {MEWMA, autocorrelation},
  file = {Full Text PDF:files/12/Smith - 2020 - Residual.pdf:application/pdf}
}
@inproceedings{lee2021,
  title = "Profile Monitoring with Deep Nets",
  author = "Lee, Kim",
  booktitle = "Proc. IISE",
  year = 2021
}
@comment{ignored}
"""

RIS = """TY  - JOUR
TI  - Nonparametric CUSUM for Count Data
AU  - Zhang, Wei
AU  - Chen, Li
PY  - 2019///
T2  - Technometrics
DO  - https://doi.org/10.1080/00401706.2019.000001
AB  - A nonparametric CUSUM.
KW  - CUSUM
KW  - counts
N1  - <p>Read <b>twice</b></p>
L1  - files/3/zhang.pdf
ER  -
TY  - JOUR
TI  - Nonparametric CUSUM for count data
AU  - Zhang, Wei
ER  -
"""

CSL = json.dumps([{"id": "x1", "type": "article-journal", "title": "Bayesian EWMA for Short Runs",
                   "author": [{"given": "Ana", "family": "Silva"}], "issued": {"date-parts": [[2022, 3]]},
                   "container-title": "QREI", "DOI": "10.1002/qre.9999", "abstract": "Short runs.",
                   "keyword": "EWMA, Bayesian"}, {"type": "book"}])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": os.path.join(self.tmp, "home"),
                                                "SPC_LAB_KNOWLEDGE": os.path.join(self.tmp, "nobuiltin")})
        self.env.start()
        os.environ.pop("SPC_LAB_MULTIUSER", None)
        os.environ.pop("SPC_LAB_DEMO", None)
        R.ZOTERO.__init__()
        self.ai = mock.patch.object(K, "_ai_ready", return_value=False)
        self.ai.start()

    def tearDown(self):
        self.ai.stop()
        self.env.stop()
        R.ZOTERO.__init__()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_queue(self):
        while True:
            r = K.queue_run({"rules_only": True})
            if not r["item"]:
                return
            self.assertEqual(r["item"]["status"], "done", r["item"].get("error"))


class ParseTests(Base):
    def test_bibtex(self):
        recs = R.parse_bibtex(BIB)
        self.assertEqual(len(recs), 2)
        a = recs[0]
        self.assertEqual(a["title"], "A Residual MEWMA Chart for Autocorrelated Data")
        self.assertEqual(a["authors"], "John Smith; Anna Müller")
        self.assertEqual(a["year"], 2020)
        self.assertEqual(a["doi"], "10.1080/00224065.2020.1234567")
        self.assertEqual(a["tags"], ["MEWMA", "autocorrelation"])
        self.assertEqual(a["files"], ["files/12/Smith - 2020 - Residual.pdf"])
        self.assertEqual(a["key"], "smith2020mewma")
        self.assertEqual(recs[1]["venue"], "Proc. IISE")
        self.assertEqual(recs[1]["year"], 2021)

    def test_ris_and_csl(self):
        recs = R.parse_ris(RIS)
        self.assertEqual(len(recs), 2)
        self.assertEqual(recs[0]["doi"], "10.1080/00401706.2019.000001")
        self.assertEqual(recs[0]["authors"], "Wei Zhang; Li Chen")
        self.assertEqual(recs[0]["notes"], "Read twice")
        self.assertEqual(recs[0]["files"], ["files/3/zhang.pdf"])
        self.assertEqual(recs[0]["tags"], ["CUSUM", "counts"])
        c = R.parse_csl(CSL)
        self.assertEqual(len(c), 1)
        self.assertEqual((c[0]["year"], c[0]["doi"], c[0]["tags"]), (2022, "10.1002/qre.9999", ["EWMA", "Bayesian"]))
        self.assertEqual(R.parse_refs(CSL)[0], "csl")
        self.assertEqual(R.parse_refs(RIS)[0], "ris")
        self.assertEqual(R.parse_refs(BIB)[0], "bibtex")
        with self.assertRaises(InputError):
            R.parse_refs("hello world")
        with self.assertRaises(InputError):
            R.parse_csl("{not json")

    def test_helpers(self):
        self.assertEqual(R.norm_doi("https://doi.org/10.1234/ABC."), "10.1234/abc")
        self.assertEqual(R.norm_title("A  Chart: for X!"), R.norm_title("a chart for x"))
        self.assertEqual(R.html_to_text("<p>a &amp; b</p><script>x</script><ul><li>c</li></ul>"), "a & b\n- c")
        self.assertEqual(R.latex_to_text(r"Caf\'{e} \& {T}ea"), "Café & Tea")


class RefsImportTests(Base):
    def test_parse_marks_duplicates_and_import(self):
        r = R.refs_api({"action": "parse", "text": RIS})
        self.assertEqual(r["found"], 2)
        self.assertEqual(r["items"][1]["dup"], "（同一文件里重复）")
        out = R.refs_api({"action": "import", "text": RIS, "use_ai": False})
        self.assertEqual(len(out["added"]), 1)
        self.assertEqual(out["skipped_dups"], 1)
        # 队列里还没处理的也算重复
        again = R.refs_api({"action": "parse", "text": RIS})
        self.assertEqual(again["items"][0]["dup"], "（队列中）")
        self.run_queue()
        cards = [c for c in K.all_cards().values() if not c["builtin"]]
        self.assertEqual(len(cards), 1)
        c = cards[0]
        self.assertEqual(c["source"], "refs")
        self.assertEqual(c["doi"], "10.1080/00401706.2019.000001")
        self.assertIn("CUSUM", c["front"]["tags"])
        self.assertIn("我的笔记", c["sections"])
        self.assertIn("摘要", c["sections"])
        # 已经是卡片了：按 DOI 认出重复
        third = R.refs_api({"action": "parse", "text": RIS})
        self.assertEqual(third["items"][0]["dup"], c["id"])
        self.assertIn("refs", [s for s in K.SOURCES])

    def test_picks_and_include_dups(self):
        out = R.refs_api({"action": "import", "text": BIB, "picks": [1], "use_ai": False})
        self.assertEqual([a["title"] for a in out["added"]], ["Profile Monitoring with Deep Nets"])
        out = R.refs_api({"action": "import", "text": BIB, "picks": [1], "include_dups": True, "use_ai": False})
        self.assertEqual(len(out["added"]), 1)
        with self.assertRaises(InputError):
            R.refs_api({"action": "import", "text": BIB, "picks": "all"})

    def test_attachment_folder(self):
        att = Path(self.tmp) / "export"
        (att / "files" / "12").mkdir(parents=True)
        from tests.test_knowledge import make_pdf, PAPER
        (att / "files" / "12" / "Smith - 2020 - Residual.pdf").write_bytes(make_pdf(PAPER.splitlines()))
        out = R.refs_api({"action": "import", "text": BIB, "picks": [0], "attach_dir": str(att), "use_ai": False})
        self.assertEqual(out["with_pdf"], 1)
        self.assertEqual(out["added"][0]["kind"], "pdf")
        self.run_queue()
        c = next(c for c in K.all_cards().values() if not c["builtin"])
        self.assertEqual(c["title"], "A Residual MEWMA Chart for Autocorrelated Data")   # 题录优先于 PDF 第一页
        with self.assertRaises(InputError):
            R.refs_api({"action": "import", "text": BIB, "attach_dir": "relative/path"})

    def test_attachment_outside_folder_ignored(self):
        att = Path(self.tmp) / "export"
        att.mkdir()
        outside = Path(self.tmp) / "secret.pdf"
        outside.write_bytes(b"%PDF-1.4 secret")
        bib = BIB.replace("files/12/Smith - 2020 - Residual.pdf", str(outside)).replace("Full Text PDF:", "")
        bib = bib.replace(str(outside) + ":application/pdf", str(outside))
        out = R.refs_api({"action": "import", "text": bib, "picks": [0], "attach_dir": str(att), "use_ai": False})
        self.assertEqual(out["with_pdf"], 0)
        os.symlink(outside, att / "secret.pdf")
        out = R.refs_api({"action": "import", "text": bib, "picks": [0], "attach_dir": str(att), "use_ai": False,
                          "include_dups": True})
        self.assertEqual(out["with_pdf"], 0)

    def test_server_mode_blocks_local_folders(self):
        with mock.patch.dict(os.environ, {"SPC_LAB_MULTIUSER": "1"}):
            with self.assertRaises(InputError):
                R.refs_api({"action": "import", "text": BIB, "attach_dir": self.tmp})
            with self.assertRaises(InputError):
                R.obsidian_api({"action": "list", "vault": self.tmp})
            self.assertFalse(R.obsidian_api({"action": "status"})["local_files"])
            # 不带附件文件夹的文献文件导入仍可用
            self.assertEqual(R.refs_api({"action": "parse", "text": BIB})["found"], 2)


class FakeResp:
    def __init__(self, body, headers=None):
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.headers = email.message.Message()
        for k, v in (headers or {}).items():
            self.headers[k] = v

    def read(self, n=-1):
        return self.body[:n] if n and n > 0 else self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


ZITEM = {"key": "ABCD1234", "data": {"key": "ABCD1234", "itemType": "journalArticle", "title": "Self-Starting EWMA",
                                     "creators": [{"creatorType": "author", "firstName": "Pat", "lastName": "Kim"}],
                                     "date": "2018-05-01", "publicationTitle": "JQT", "DOI": "10.1234/xyz",
                                     "abstractNote": "An EWMA.", "tags": [{"tag": "EWMA"}], "extra": ""},
         "meta": {"numChildren": 2}}


class ZoteroTests(Base):
    def fake(self, routes, calls):
        def opener(req, timeout=None):
            url = req.full_url
            calls.append((url, req.get_header("Zotero-api-key"), req.unredirected_hdrs.get("Zotero-api-key")))
            for frag, resp in routes:
                if frag in url:
                    if isinstance(resp, Exception):
                        raise resp
                    return resp() if callable(resp) else resp
            raise AssertionError("unexpected " + url)
        return opener

    def test_config_status_forget_never_returns_key(self):
        calls = []
        key = "AbCdEfGhIjKlMnOpQrStUvWx"
        routes = [("/keys/current", FakeResp({"userID": 4242, "username": "pat",
                                               "access": {"user": {"library": True, "files": True, "notes": True}}}))]
        with mock.patch.object(R, "_urlopen", self.fake(routes, calls)):
            r = R.zotero_api({"action": "config", "api_key": key, "library_type": "user", "remember": True})
        self.assertEqual((r["library_id"], r["user_id"], r["can_files"], r["has_key"]), ("4242", "4242", True, True))
        self.assertNotIn(key, json.dumps(r))
        self.assertTrue(calls[0][0].startswith("https://api.zotero.org/keys/current"))
        self.assertEqual(calls[0][2], key)            # 密钥只放在不随跳转转发的请求头里
        f = Path(r["settings_file"])
        self.assertTrue(f.is_file())
        if os.name != "nt":   # Windows 不用 Unix 权限位
            self.assertEqual(oct(f.stat().st_mode & 0o777), "0o600")
        # 重新加载（模拟重启）后还记得
        R.ZOTERO.__init__()
        st = R.zotero_api({"action": "status"})
        self.assertTrue(st["has_key"] and st["remember"])
        self.assertNotIn(key, json.dumps(st))
        R.zotero_api({"action": "forget"})
        self.assertFalse(f.exists())
        self.assertFalse(R.zotero_api({"action": "status"})["has_key"])
        with self.assertRaises(InputError):
            R.zotero_api({"action": "collections"})

    def test_not_remembered_stays_in_memory(self):
        routes = [("/keys/current", FakeResp({"userID": 1, "access": {"user": {"library": True}}}))]
        with mock.patch.object(R, "_urlopen", self.fake(routes, [])):
            r = R.zotero_api({"action": "config", "api_key": "A" * 24, "remember": False})
        self.assertFalse(Path(r["settings_file"]).exists())
        self.assertFalse(r["can_files"])
        self.assertTrue(r["has_key"])
        with self.assertRaises(InputError):
            R.zotero_api({"action": "config", "api_key": "bad key!"})

    def configure(self):
        routes = [("/keys/current", FakeResp({"userID": 7, "access": {"user": {"library": True, "files": True}}}))]
        with mock.patch.object(R, "_urlopen", self.fake(routes, [])):
            R.zotero_api({"action": "config", "api_key": "B" * 24})

    def test_collections_items_import_with_pdf_and_notes(self):
        self.configure()
        from tests.test_knowledge import make_pdf, PAPER
        pdf = make_pdf(PAPER.splitlines())
        calls = []
        routes = [
            ("/collections?", FakeResp([{"key": "COLL0001", "data": {"name": "SPC", "parentCollection": False},
                                         "meta": {"numItems": 3}},
                                        {"key": "COLL0002", "data": {"name": "EWMA", "parentCollection": "COLL0001"}}],
                                       {"Total-Results": "2"})),
            ("/collections/COLL0001/items/top", FakeResp([ZITEM, {"key": "NOTE0001", "data": {"itemType": "note"}}],
                                                         {"Total-Results": "2"})),
            ("/items/ABCD1234/children", FakeResp([
                {"key": "NOTE0002", "data": {"itemType": "note", "note": "<p>My <b>reading</b> note</p>"}},
                {"key": "ATTC0001", "data": {"itemType": "attachment", "contentType": "application/pdf",
                                             "linkMode": "imported_file"}}])),
            ("/items/ATTC0001/file", FakeResp(pdf)),
            ("/items?", FakeResp([ZITEM])),
        ]
        with mock.patch.object(R, "_urlopen", self.fake(routes, calls)):
            cols = R.zotero_api({"action": "collections"})["collections"]
            self.assertEqual([c["path"] for c in cols], ["SPC", "SPC / EWMA"])
            items = R.zotero_api({"action": "items", "collection": "COLL0001"})
            self.assertEqual([i["key"] for i in items["items"]], ["ABCD1234"])
            self.assertEqual(items["items"][0]["dup"], "")
            out = R.zotero_api({"action": "import", "keys": ["ABCD1234"], "use_ai": False})
        self.assertTrue(all(u.startswith("https://api.zotero.org/users/7/") for u, _, _ in calls))
        self.assertEqual((len(out["added"]), out["with_pdf"]), (1, 1))
        self.assertEqual(out["added"][0]["kind"], "pdf")
        self.run_queue()
        c = next(c for c in K.all_cards().values() if not c["builtin"])
        self.assertEqual(c["source"], "zotero")
        self.assertEqual(c["title"], "Self-Starting EWMA")
        self.assertEqual(c["front"]["zotero_url"], "zotero://select/library/items/ABCD1234")
        self.assertIn("My reading note", c["sections"]["我的笔记（来自 Zotero）"])
        # 再导入：按 DOI 认出重复，跳过
        with mock.patch.object(R, "_urlopen", self.fake(routes, [])):
            again = R.zotero_api({"action": "import", "keys": ["ABCD1234"], "use_ai": False})
        self.assertEqual((len(again["added"]), again["skipped_dups"]), (0, 1))

    def test_test_connection_saves_nothing_and_keys(self):
        calls = []
        key = "CdEfGhIjKlMnOpQrStUvWxYz"
        routes = [("/keys/current", FakeResp({"userID": 99, "username": "ann",
                                               "access": {"user": {"library": True, "files": False}}})),
                  ("/users/99/items/top?", FakeResp(b"", {"Total-Results": "42"}))]
        with mock.patch.object(R, "_urlopen", self.fake(routes, calls)):
            r = R.zotero_api({"action": "test", "api_key": key, "library_type": "user"})
        self.assertTrue(r["ok"])
        self.assertEqual((r["items"], r["can_files"], r["library_id"]), (42, False, "99"))
        self.assertIn("没有保存", r["message"])
        self.assertNotIn(key, json.dumps(r))
        st = R.zotero_api({"action": "status"})
        self.assertFalse(st["has_key"])
        self.assertFalse(Path(st["settings_file"]).exists())
        self.assertTrue(all(c[2] == key for c in calls))
        # 整个文献集：format=keys 的纯文本键列表，去重、过滤不合格式的
        self.configure()
        routes = [("/collections/COLL0001/items/top?", FakeResp(b"ABCD1234\nEFGH5678\nABCD1234\nbad-key\n"))]
        calls = []
        with mock.patch.object(R, "_urlopen", self.fake(routes, calls)):
            k = R.zotero_api({"action": "keys", "collection": "COLL0001"})
        self.assertEqual((k["keys"], k["total"], k["truncated"]), (["ABCD1234", "EFGH5678"], 2, False))
        self.assertIn("format=keys", calls[0][0])
        with self.assertRaises(InputError):
            R.zotero_api({"action": "keys", "collection": "../x"})

    def test_errors_and_validation(self):
        self.configure()
        err = urllib.error.HTTPError("u", 403, "no", email.message.Message(), io.BytesIO(b""))
        with mock.patch.object(R, "_urlopen", self.fake([("/collections", err)], [])):
            with self.assertRaisesRegex(InputError, "拒绝访问"):
                R.zotero_api({"action": "collections"})
        with mock.patch.object(R, "_urlopen", self.fake([("/collections", urllib.error.URLError("x"))], [])):
            with self.assertRaisesRegex(InputError, "连不上"):
                R.zotero_api({"action": "collections"})
        with self.assertRaises(InputError):
            R.zotero_api({"action": "import", "keys": ["../etc"]})
        with self.assertRaises(InputError):
            R.zotero_api({"action": "items", "collection": "x/y"})
        with mock.patch.dict(os.environ, {"SPC_LAB_DEMO": "1"}):
            with self.assertRaisesRegex(InputError, "在线演示"):
                R.zotero_api({"action": "collections"})


class ObsidianTests(Base):
    def setUp(self):
        super().setUp()
        self.vault = Path(self.tmp) / "My Vault"
        (self.vault / ".obsidian").mkdir(parents=True)
        (self.vault / "Papers").mkdir()
        (self.vault / "Papers" / "Kim 2018.md").write_text(
            "---\ntitle: Self-Starting EWMA\nauthors:\n  - Pat Kim\nyear: 2018\ndoi: 10.1234/xyz\ntags: [spc, ewma]\n---\n"
            "# Notes\nThe chart is #self-starting and links [[Hotelling T2]] and [[EWMA|ewma]].\n"
            "```\n#notatag\n```\n" + "More text. " * 30, "utf-8")
        (self.vault / "Daily.md").write_text("# Today\n#journal nothing", "utf-8")
        (self.vault / ".obsidian" / "x.md").write_text("hidden", "utf-8")
        outside = Path(self.tmp) / "outside"
        outside.mkdir()
        (outside / "secret.md").write_text("secret", "utf-8")
        os.symlink(outside, self.vault / "link")
        os.symlink(outside / "secret.md", self.vault / "s.md")

    def test_list_filters_and_skips_symlinks(self):
        r = R.obsidian_api({"action": "list", "vault": str(self.vault)})
        paths = sorted(n["path"] for n in r["notes"])
        self.assertEqual(paths, ["Daily.md", "Papers/Kim 2018.md"])
        self.assertTrue(r["is_obsidian"])
        n = next(x for x in r["notes"] if x["path"].startswith("Papers"))
        self.assertEqual(set(n["tags"]), {"spc", "ewma", "self-starting"})
        self.assertEqual(n["links"], 2)
        r2 = R.obsidian_api({"action": "list", "vault": str(self.vault), "tag": "journal"})
        self.assertEqual([x["path"] for x in r2["notes"]], ["Daily.md"])
        r3 = R.obsidian_api({"action": "list", "vault": str(self.vault), "folder": "Papers"})
        self.assertEqual(len(r3["notes"]), 1)
        for bad in ("../outside", "link", ".obsidian", "/etc"):
            with self.assertRaises(InputError):
                R.obsidian_api({"action": "list", "vault": str(self.vault), "folder": bad})
        with self.assertRaises(InputError):
            R.obsidian_api({"action": "list", "vault": "relative/vault"})

    def test_parse_note(self):
        n = R.parse_note("---\ntags: a, b\n---\n# T\n#c/d text [[X#h|y]] ![[img.png]] `#e`", "stem")
        self.assertEqual(n["title"], "T")
        self.assertEqual(n["tags"], ["a", "b", "c/d"])
        self.assertEqual(n["links"], ["X"])
        self.assertTrue(R._tag_match(["c/d"], "c"))

    def test_import_and_export_roundtrip(self):
        out = R.obsidian_api({"action": "import", "vault": str(self.vault), "paths": ["Papers/Kim 2018.md"],
                              "use_ai": False})
        self.assertEqual(len(out["added"]), 1)
        for bad in (["../outside/secret.md"], ["s.md"], ["link/secret.md"]):
            r = R.obsidian_api({"action": "import", "vault": str(self.vault), "paths": bad, "use_ai": False})
            self.assertEqual(r["added"], [])
            self.assertTrue(r["errors"])
        self.run_queue()
        c = next(c for c in K.all_cards().values() if not c["builtin"])
        self.assertEqual((c["source"], c["title"], c["doi"]), ("obsidian", "Self-Starting EWMA", "10.1234/xyz"))
        self.assertEqual(c["front"]["obsidian_url"], "obsidian://open?vault=My%20Vault&file=Papers%2FKim%202018")
        self.assertEqual(c["front"]["obsidian_file"], "Papers/Kim 2018.md")
        self.assertIn("Hotelling T2", c["front"]["links"])
        self.assertIn("我的笔记（来自 Obsidian）", c["sections"])
        # 导出：新文件
        e = R.obsidian_api({"action": "export", "vault": str(self.vault), "subfolder": "SPC 卡片"})
        self.assertEqual(e["counts"]["written"], 1)
        f = self.vault / e["results"][0]["file"]
        text = f.read_text("utf-8")
        front, _ = K.parse_front_matter(text)
        self.assertEqual((front["title"], front["year"], front["doi"], front["spc_card_id"]),
                         ("Self-Starting EWMA", 2018, "10.1234/xyz", c["id"]))
        self.assertIn("spc-知识卡片", front["tags"])
        self.assertEqual(front["authors"], ["Pat Kim"])
        # 再导出：不勾选更新时不动；勾选更新时只覆盖本程序导出的那篇
        e2 = R.obsidian_api({"action": "export", "vault": str(self.vault), "subfolder": "SPC 卡片"})
        self.assertEqual(e2["counts"]["exists"], 1)
        f.write_text(text + "\nextra", "utf-8")
        e3 = R.obsidian_api({"action": "export", "vault": str(self.vault), "subfolder": "SPC 卡片", "update": True})
        self.assertEqual(e3["counts"]["updated"], 1)
        self.assertNotIn("extra", f.read_text("utf-8"))
        # 用户自己的同名笔记绝不覆盖：另起新名字
        f.write_text("my own note", "utf-8")
        e4 = R.obsidian_api({"action": "export", "vault": str(self.vault), "subfolder": "SPC 卡片", "update": True})
        self.assertEqual(e4["counts"]["renamed"], 1)
        self.assertEqual(f.read_text("utf-8"), "my own note")
        self.assertTrue(e4["results"][0]["file"].endswith("(2).md"))
        # 导出的卡片列出来时标为“本控制台导出”，导入时默认跳过
        lst = R.obsidian_api({"action": "list", "vault": str(self.vault), "folder": "SPC 卡片"})
        self.assertTrue(any(n["exported_by_console"] for n in lst["notes"]))

    def test_export_path_safety(self):
        K.save_card({"id": "c1", "title": "T1", "sections": {"研究问题": "x"}})
        for bad in ("../out", "link", ".obsidian/x", "/tmp/x", ""):
            with self.assertRaises(InputError):
                R.obsidian_api({"action": "export", "vault": str(self.vault), "subfolder": bad})
        self.assertFalse((Path(self.tmp) / "out").exists())
        self.assertEqual(os.listdir(Path(self.tmp) / "outside"), ["secret.md"])


class ParserEdgeTests(Base):
    def test_bibtex_strings_concat_parens_and_latex(self):
        bib = r"""
@String{qrei = {Quality and Reliability Engineering International}}
@preamble{"\newcommand{\noop}[1]{}"}
@Article(m1,
  title = "An {EWMA} " # {Chart for $\lambda$ and \v{S}tatistics},
  author = {{World Health Organization} and M{\"u}ller, Jr., Hans and de la Cruz, Ana and others},
  journal = qrei, month = mar, year = 2017,
  doi = {10.1002/QRE.2\_1},
  abstract = {Mentions @article{fake, title={Not an entry}} inside the abstract.},
  keywords = {EWMA; Phase {II}}
)
@misc{arx, title = {A preprint}, eprint = {2101.01234}, archivePrefix = {arXiv}, author = "Lee, K."}
"""
        recs = R.parse_bibtex(bib)
        self.assertEqual([r["key"] for r in recs], ["m1", "arx"])
        a = recs[0]
        self.assertEqual(a["title"], "An EWMA Chart for λ and Š" + "tatistics")
        self.assertEqual(a["authors"], "World Health Organization; Hans Müller Jr.; Ana de la Cruz; et al.")
        self.assertEqual(a["venue"], "Quality and Reliability Engineering International")
        self.assertEqual((a["year"], a["doi"]), (2017, "10.1002/qre.2_1"))
        self.assertEqual(a["tags"], ["EWMA", "Phase II"])
        self.assertIn("Not an entry", a["abstract"])
        self.assertEqual(recs[1]["arxiv"], "2101.01234")
        self.assertEqual(R.latex_to_text(r"{\'E}cole \c{c}a \ss{} \o{} 50\% --- \emph{x} \{y\}"), "École ça ß ø 50% — x {y}")

    def test_ris_multivalue_continuation_and_missing_er(self):
        ris = ("TY  - JOUR\r\nTI  - Adaptive CUSUM\r\nAU  - Wu, Z.\r\nA1  - Tian, Y.\r\nPY  - 2005/01/01/\r\n"
               "JO  - IIE Transactions\r\nAB  - First line of the abstract\r\ncontinues here.\r\n"
               "KW  - CUSUM; adaptive\r\nKW  - ATS\r\nN1  - note one\r\nN1  - <p>note two</p>\r\n"
               "UR  - https://doi.org/10.1080/0740817\r\nER  - \r\n"
               "TY - JOUR\nT1 - No end record\nY1 - 1999\n")
        recs = R.parse_ris(ris)
        self.assertEqual(len(recs), 2)
        a = recs[0]
        self.assertEqual(a["authors"], "Z. Wu; Y. Tian")
        self.assertEqual(a["abstract"], "First line of the abstract\ncontinues here.")
        self.assertEqual(a["tags"], ["CUSUM", "adaptive", "ATS"])
        self.assertEqual(a["notes"], "note one\n\nnote two")
        self.assertEqual((a["venue"], a["year"], a["doi"]), ("IIE Transactions", 2005, "10.1080/0740817"))
        self.assertEqual((recs[1]["title"], recs[1]["year"]), ("No end record", 1999))
        self.assertEqual(R.detect_format("TY - JOUR\n"), "ris")

    def test_csl_variants(self):
        csl = json.dumps({"items": [
            {"id": 3, "title": ["<i>X̄</i> chart &amp; more"], "container-title": ["JQT"],
             "author": [{"given": "Ludwig", "non-dropping-particle": "van", "family": "Beethoven", "suffix": "Jr."},
                        {"literal": "SPC Group"}],
             "issued": {"date-parts": [["2015", "6"]]}, "keyword": ["a", "b"]},
            {"title": "Raw date", "issued": {"raw": "circa 1931"}},
            {"title": "String issued", "issued": "2001-02"}]})
        c = R.parse_csl(csl)
        self.assertEqual(c[0]["title"], "X̄ chart & more")
        self.assertEqual(c[0]["authors"], "Ludwig van Beethoven Jr.; SPC Group")
        self.assertEqual((c[0]["year"], c[0]["venue"], c[0]["tags"], c[0]["key"]), (2015, "JQT", ["a", "b"], "3"))
        self.assertEqual((c[1]["year"], c[2]["year"]), (1931, 2001))

    def test_dedup_title_needs_same_year(self):
        bib = ("@article{a, title={Monitoring Profiles with Splines}, year={2010}}\n"
               "@article{b, title={Monitoring profiles with splines.}, year={2012}}\n"
               "@article{c, title={Monitoring Profiles With Splines}}\n")
        r = R.refs_api({"action": "parse", "text": bib})
        self.assertEqual([bool(i["dup"]) for i in r["items"]], [False, False, True])


class ExportTests(Base):
    def cards(self):
        K.save_card({"id": "smith2020", "title": "A Residual {MEWMA} Chart & 50% More_Fun",
                     "authors": "John Smith; Anna Müller; World Health Organization", "year": 2020,
                     "venue": "Journal of Quality Technology", "doi": "10.1080/00224065.2020.1234567",
                     "front": {"tags": ["MEWMA", "autocorrelation"], "related": ["lee2021"]},
                     "sections": {"摘要": "We propose a chart.", "研究问题": "x"}})
        K.save_card({"id": "lee2021", "title": "Profile Monitoring", "authors": "Lee, Kim", "year": 2021,
                     "arxiv": "2101.01234", "sections": {"研究问题": "y"}})
        K.save_card({"id": "kim2018", "title": "Self-Starting EWMA", "year": 2018,
                     "front": {"links": ["Profile Monitoring", "Unknown note"]}, "sections": {"研究问题": "z"}})

    def test_bibtex_ris_csl_roundtrip(self):
        self.cards()
        b = R.refs_api({"action": "export", "fmt": "bibtex"})
        self.assertEqual(b["count"], 3)
        self.assertTrue(b["name"].endswith(".bib"))
        back = {r["title"]: r for r in R.parse_bibtex(b["text"])}
        s = back["A Residual {MEWMA} Chart & 50% More_Fun"]
        self.assertEqual(s["authors"], "John Smith; Anna Müller; World Health Organization")
        self.assertEqual((s["year"], s["doi"], s["venue"]), (2020, "10.1080/00224065.2020.1234567",
                                                              "Journal of Quality Technology"))
        self.assertEqual(s["tags"], ["MEWMA", "autocorrelation"])
        self.assertEqual(s["abstract"], "We propose a chart.")
        self.assertEqual(back["Profile Monitoring"]["arxiv"], "2101.01234")
        self.assertEqual(len({r["key"] for r in R.parse_bibtex(b["text"])}), 3)
        ris = R.refs_api({"action": "export", "fmt": "ris"})
        rr = {r["title"]: r for r in R.parse_ris(ris["text"])}
        self.assertEqual(rr["Profile Monitoring"]["authors"], "Kim Lee")
        self.assertEqual(rr["A Residual {MEWMA} Chart & 50% More_Fun"]["doi"], "10.1080/00224065.2020.1234567")
        csl = R.refs_api({"action": "export", "fmt": "csl"})
        cc = {r["title"]: r for r in R.parse_csl(csl["text"])}
        self.assertEqual(cc["Self-Starting EWMA"]["year"], 2018)
        self.assertEqual(cc["A Residual {MEWMA} Chart & 50% More_Fun"]["authors"],
                         "John Smith; Anna Müller; World Health Organization")
        # 再导入：全部认作重复
        again = R.refs_api({"action": "parse", "text": b["text"]})
        self.assertEqual(again["duplicates"], 3)
        with self.assertRaises(InputError):
            R.refs_api({"action": "export", "fmt": "docx"})

    def test_related_and_vault_zip(self):
        import zipfile
        self.cards()
        from spc_lab.studio import knowledge_api as KA, refsync
        rel = refsync.related_map(K.all_cards())
        self.assertEqual(sorted(rel["lee2021"]), ["kim2018", "smith2020"])
        self.assertEqual([x["id"] for x in KA.get_api({"id": "smith2020"})["card"]["related"]], ["lee2021"])
        r = R.obsidian_api({"action": "export_zip", "folder": "SPC 卡片"})
        self.assertEqual((r["count"], r["links"]), (3, 2))
        z = zipfile.ZipFile(io.BytesIO(__import__("base64").b64decode(r["base64"])))
        names = sorted(z.namelist())
        self.assertIn("SPC 卡片/00 知识卡片索引.md", names)
        self.assertEqual(len(names), 4)
        lee = z.read("SPC 卡片/Profile Monitoring.md").decode()
        front, body = K.parse_front_matter(lee)
        self.assertEqual(front["spc_card_id"], "lee2021")
        self.assertIn("[[Self-Starting EWMA]]", body)
        self.assertIn("[[A Residual {MEWMA} Chart & 50% More_Fun]]", body)
        idx = z.read("SPC 卡片/00 知识卡片索引.md").decode()
        self.assertIn("[[Profile Monitoring]]", idx)
        # 导出的压缩包再导入：都是本控制台导出的卡片，默认跳过
        out = R.obsidian_api({"action": "zip_import", "zip_base64": r["base64"], "filename": r["name"],
                              "paths": [n.split("/", 1)[1] for n in z.namelist() if "索引" not in n], "use_ai": False})
        self.assertEqual(out["errors"], [])
        self.assertEqual((len(out["added"]), out["skipped_dups"]), (0, 3))


def make_zip(entries):
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data, mode in entries:
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            if mode:
                info.external_attr = mode << 16
            z.writestr(info, data)
    import base64
    return base64.b64encode(buf.getvalue()).decode()


class VaultZipTests(Base):
    NOTE = ("---\ntitle: Self-Starting EWMA\nyear: 2018\ndoi: 10.1234/xyz\ntags: [spc]\n---\n"
            "Links [[Other Note]] and #ewma. " + "Body text. " * 30)

    def test_list_import_and_unsafe_entries(self):
        b64 = make_zip([
            ("My Vault/Papers/Kim 2018.md", self.NOTE, 0o100644),
            ("My Vault/Other Note.md", "# Other Note\nplain", 0),
            ("My Vault/.obsidian/app.json", "{}", 0),
            ("My Vault/.trash/old.md", "old", 0),
            ("__MACOSX/My Vault/._Kim 2018.md", "junk", 0),
            ("../evil.md", "evil", 0),
            ("/abs/evil.md", "evil", 0),
            ("My Vault/link.md", "/etc/passwd", 0o120777),
            ("My Vault/big.md", "x" * (R.MAX_NOTE_BYTES + 10), 0),
        ])
        cwd_before = set(os.listdir(self.tmp))
        r = R.obsidian_api({"action": "zip_list", "zip_base64": b64, "filename": "vault.zip"})
        self.assertEqual(r["vault_name"], "My Vault")
        self.assertTrue(r["is_obsidian"])
        self.assertEqual(sorted(n["path"] for n in r["notes"]), ["Other Note.md", "Papers/Kim 2018.md"])
        self.assertGreaterEqual(r["rejected"], 3)       # ../、绝对路径、符号链接
        self.assertGreaterEqual(r["skipped"], 4)
        r2 = R.obsidian_api({"action": "zip_list", "zip_base64": b64, "tag": "ewma"})
        self.assertEqual([n["path"] for n in r2["notes"]], ["Papers/Kim 2018.md"])
        out = R.obsidian_api({"action": "zip_import", "zip_base64": b64, "filename": "vault.zip", "use_ai": False,
                              "paths": ["Papers/Kim 2018.md", "Other Note.md", "../evil.md", "link.md"]})
        self.assertEqual(len(out["added"]), 2)
        self.assertEqual(len(out["errors"]), 2)
        self.assertEqual(set(os.listdir(self.tmp)) - {"home"}, cwd_before - {"home"})   # 什么都没解压到硬盘
        self.assertFalse((Path(self.tmp).parent / "evil.md").exists())
        self.run_queue()
        cards = {c["title"]: c for c in K.all_cards().values() if not c["builtin"]}
        kim = cards["Self-Starting EWMA"]
        self.assertEqual(kim["front"]["obsidian_url"], "obsidian://open?vault=My%20Vault&file=Papers%2FKim%202018")
        from spc_lab.studio import refsync
        self.assertEqual(refsync.related_map(K.all_cards())[kim["id"]], [cards["Other Note"]["id"]])

    def test_bad_zip_and_limits(self):
        with self.assertRaisesRegex(InputError, "zip"):
            R.obsidian_api({"action": "zip_list", "zip_base64": "bm90IGEgemlw"})
        with self.assertRaises(InputError):
            R.obsidian_api({"action": "zip_list", "zip_base64": ""})
        with mock.patch("spc_lab.studio.refsync.MAX_ZIP_BYTES", 10):
            with self.assertRaisesRegex(InputError, "太大"):
                R.obsidian_api({"action": "zip_list", "zip_base64": make_zip([("a.md", "x" * 100, 0)])})
        # 压缩炸弹式的条目（解压后远大于上限）不读
        bomb = make_zip([("bomb.md", "a" * (2 * 1024 * 1024), 0), ("ok.md", "# OK\nfine", 0)])
        r = R.obsidian_api({"action": "zip_list", "zip_base64": bomb, "filename": "v.zip"})
        self.assertEqual([n["path"] for n in r["notes"]], ["ok.md"])
        self.assertEqual(r["vault_name"], "v")


class WiringTests(unittest.TestCase):
    def test_routes_registered(self):
        for r in ("/api/knowledge/refs", "/api/knowledge/zotero", "/api/knowledge/obsidian"):
            self.assertIn(r, server.ROUTES)
        self.assertGreaterEqual(server.BIG_BODY["/api/knowledge/refs"], 10 * 1024 * 1024)

    def test_static_wiring(self):
        html = (STATIC / "index.html").read_text("utf-8")
        self.assertIn("/static/refimport.js", html)
        self.assertLess(html.index("/static/refimport.js"), html.index("/static/knowledge.js"))
        js = (STATIC / "refimport.js").read_text("utf-8")
        for s in ("/api/knowledge/zotero", "/api/knowledge/obsidian", "/api/knowledge/refs", "忘记 Zotero 密钥",
                  "测试连接", "导入整个文献集", "zip_", "export_zip", "kbSyncPanel"):
            self.assertIn(s, js)
        self.assertIn("kbSyncPanel()", (STATIC / "knowledge.js").read_text("utf-8"))
        self.assertIn('"导入与同步": "Import & sync"', (STATIC / "i18n.js").read_text("utf-8"))
        self.assertNotIn("innerHTML =", js.replace('innerHTML = ""', ""))

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_node_check(self):
        for f in ("refimport.js", "knowledge.js", "i18n.js"):
            subprocess.run(["node", "--check", str(STATIC / f)], check=True, capture_output=True)


@unittest.skipUnless(shutil.which("node"), "需要 node")
class PanelNodeTests(unittest.TestCase):
    """在 node 的小假 DOM 里搭起“导入与同步”面板，点几下，确认标签页、来源切换、识别与导出按钮能走通。"""
    def test_sync_panel_in_fake_dom(self):
        from tests.test_panels import FAKE_DOM
        scenario = r"""
global.URL = { createObjectURL: () => "blob:x", revokeObjectURL: () => {} };   // 导出改走公共 saveFile（会回收地址）
const answers = {
  "/api/knowledge/list": { cards: [], facets: { charts: [], data_types: [], years: [], sources: [] }, sections: [] },
  "/api/knowledge/ingest": { queue: [], remaining: 0, done: 0 },
  "/api/knowledge/obsidian": { local_files: true },
  "/api/knowledge/zotero": { has_key: false, library_type: "user" },
};
global.fetch = (url, opt) => {
  const body = opt && opt.body ? JSON.parse(opt.body) : {};
  posted.push({ url, body });
  let res = answers[url];
  if (url === "/api/knowledge/refs" && body.action === "parse")
    res = { format: "bibtex", found: 2, duplicates: 1, local_files: true,
            items: [{ title: "T1", authors: "A", year: 2020, venue: "V", dup: "" }, { title: "T2", dup: "c9" }] };
  if (url === "/api/knowledge/refs" && body.action === "export") res = { text: "@misc{a, title={T}}", name: "x.bib", mime: "application/x-bibtex", count: 1 };
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(res || {}) });
};
for (const f of ["knowledge.js", "refimport.js", "i18n.js"]) vm.runInThisContext(fs.readFileSync(dir + "/" + f, "utf8"), { filename: f });
const box = document.createElement("div"); box.setAttribute("id", "knowledgeBox"); document.body.append(box);
KB_INITED = false; knowledgeInit();
(async () => {
  await tick(); await tick();
  const out = {};
  const sync = document.getElementById("kbSync");
  out.hasPanel = !!sync && sync.firstElementChild.textContent.startsWith("导入与同步");
  const tabs = sync.querySelector(".ri-tabs").children;   // 假 DOM 的选择器只认最后一段，所以直接取子元素
  out.tabs = tabs.map(b => b.textContent);
  out.visible0 = sync.querySelectorAll(".ri-sub").filter(p => !p.classList.contains("kb-hidden")).map(p => p.dataset.sub);
  tabs[1].click();
  out.visible1 = sync.querySelectorAll(".ri-sub").filter(p => !p.classList.contains("kb-hidden")).map(p => p.dataset.sub);
  document.querySelector(".ri-obs-src").children[1].click();
  out.zipShown = !document.getElementById("riOZipBox").classList.contains("kb-hidden");
  await riOList();
  out.zipMsg = document.getElementById("riOMsg").textContent;
  document.getElementById("riRText").value = "@misc{a, title={T}}";
  await riRParse();
  out.rows = document.getElementById("riRList").querySelectorAll("input").map(c => c.checked);
  const blocks = sync.querySelectorAll(".ri-block"), bib = blocks[blocks.length - 1].querySelectorAll("button")[0];
  bib.click(); await tick();
  out.exported = posted.filter(p => p.body.action === "export").map(p => p.body.fmt);
  out.xmsg = document.getElementById("riXMsg").textContent;
  out.en = trEn("导入与同步");
  console.log(JSON.stringify(out));
})();
"""
        from tests.test_panels import run_node
        out = run_node(scenario)
        self.assertTrue(out["hasPanel"])
        self.assertEqual(out["tabs"], ["Zotero", "Obsidian", "文献文件（BibTeX·RIS·CSL JSON）"])
        self.assertEqual(out["visible0"], ["zotero"])
        self.assertEqual(out["visible1"], ["obsidian"])
        self.assertTrue(out["zipShown"])
        self.assertIn(".zip", out["zipMsg"])
        self.assertEqual(out["rows"], [True, False])          # 重复的默认不勾选
        self.assertEqual(out["exported"], ["bibtex"])
        self.assertIn("已导出 1 张卡片为 BibTeX", out["xmsg"])
        self.assertEqual(out["en"], "Import & sync")


if __name__ == "__main__":
    unittest.main()
