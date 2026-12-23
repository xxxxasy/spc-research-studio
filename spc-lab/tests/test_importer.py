"""数据导入：CSV / xlsx 读取、上传接口与数据整理的测试。xlsx 文件在测试里用标准库现场拼出来。"""
import http.client
import io
import json
import threading
import unittest
import zipfile
from urllib.parse import quote

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab.studio import api, importer
    from spc_lab.studio.server import make_server
    from spc_lab.studio.store import STORE

M = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


# 导入后会按设置自动存进“我的数据集”：用临时个人目录，不碰电脑上的真实数据集库
import os as _os
import shutil as _shutil
import tempfile as _tempfile
_HOME = {}


def setUpModule():
    _HOME["old"] = _os.environ.get("SPC_LAB_HOME")
    _HOME["tmp"] = _tempfile.mkdtemp()
    _os.environ["SPC_LAB_HOME"] = _HOME["tmp"]


def tearDownModule():
    if _HOME.get("old") is None:
        _os.environ.pop("SPC_LAB_HOME", None)
    else:
        _os.environ["SPC_LAB_HOME"] = _HOME["old"]
    _shutil.rmtree(_HOME.get("tmp", ""), ignore_errors=True)


def make_xlsx(sheets, shared=None, extra=None, raw=None):
    """sheets: [(名称, 工作表 xml 的 sheetData 内容)]；shared: 共享字符串列表。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml",
                   f'<workbook xmlns="{M}" xmlns:r="{R}"><sheets>'
                   + "".join(f'<sheet name="{n}" sheetId="{i+1}" r:id="rId{i+1}"/>' for i, (n, _) in enumerate(sheets))
                   + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join(f'<Relationship Id="rId{i+1}" Target="worksheets/sheet{i+1}.xml"/>' for i in range(len(sheets)))
                   + "</Relationships>")
        for i, (_, data) in enumerate(sheets):
            z.writestr(f"xl/worksheets/sheet{i+1}.xml",
                       raw or f'<worksheet xmlns="{M}"><sheetData>{data}</sheetData></worksheet>')
        if shared is not None:
            z.writestr("xl/sharedStrings.xml",
                       f'<sst xmlns="{M}">' + "".join(f"<si><t>{s}</t></si>" for s in shared) + "</sst>")
        for name, body in (extra or {}).items():
            z.writestr(name, body)
    return buf.getvalue()


SHEET1 = ('<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="s"><v>2</v></c></row>'
          '<row r="2"><c r="A2"><v>10.5</v></c><c r="B2" t="s"><v>3</v></c><c r="C2" t="b"><v>1</v></c></row>'
          '<row r="3"><c r="A3" t="e"><v>#DIV/0!</v></c><c r="B3" t="inlineStr"><is><t>夜班</t></is></c></row>'
          '<row r="5"><c r="A5"><v>11</v></c><c r="C5" t="b"><v>0</v></c></row>')
SHARED = ["直径", "班次", "合格", "白班"]


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ReaderTests(unittest.TestCase):
    def test_csv_encodings_delimiters_and_missing(self):
        text = "# 注释行\n直径,温度,批次\n10.1,20%,A\n NA ,30%,B\n10.3,,C\n"
        for enc in ("utf-8", "utf-8-sig", "gb18030"):
            out = importer.read_file(text.encode(enc), "a.csv")
            cols = importer.to_columns(out["sheets"][0]["rows"])
            self.assertEqual(cols["kinds"], {"直径": "number", "温度": "number", "批次": "text"}, enc)
            np.testing.assert_allclose(cols["columns"]["直径"], [10.1, np.nan, 10.3])
            np.testing.assert_allclose(cols["columns"]["温度"], [0.2, 0.3, np.nan])
        tab = importer.read_file("x\ty\n1\t2\n3\t4\n".encode(), "b.tsv")
        self.assertEqual(tab["sheets"][0]["rows"], [["x", "y"], ["1", "2"], ["3", "4"]])
        semi = importer.read_file("x;y\n1;2\n".encode(), "c.txt")
        self.assertEqual(semi["sheets"][0]["rows"][1], ["1", "2"])

    def test_header_skip_and_duplicates(self):
        rows = [["标题行"], ["a", "a", ""], ["1", "2", "3"], ["4", "5", "6"], ["", "", ""]]
        cols = importer.to_columns(rows, header=True, skip=1)
        self.assertEqual(list(cols["columns"]), ["a", "a_", "C3"])
        self.assertEqual(len(cols["columns"]["a"]), 2)  # 末尾空行被去掉
        nohead = importer.to_columns(rows[2:], header=False)
        self.assertEqual(list(nohead["columns"]), ["C1", "C2", "C3"])
        with self.assertRaises(importer.ImportError_):
            importer.to_columns([["a", "b"]])

    def test_xlsx(self):
        out = importer.read_file(make_xlsx([("数据", SHEET1), ("空", "")], SHARED), "x.xlsx")
        self.assertEqual(out["kind"], "xlsx")
        self.assertEqual([s["name"] for s in out["sheets"]], ["数据", "空"])
        rows = out["sheets"][0]["rows"]
        self.assertEqual(rows[1], ["10.5", "白班", "TRUE"])
        self.assertEqual(rows[2], ["", "夜班"])
        self.assertEqual(rows[3], [])  # 第 4 行不存在，补空行
        cols = importer.to_columns(rows)
        np.testing.assert_allclose(cols["columns"]["直径"], [10.5, np.nan, np.nan, 11])
        self.assertEqual(cols["kinds"]["班次"], "text")

    def test_rejections(self):
        with self.assertRaises(importer.ImportError_):
            importer.read_file(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100, "old.xls")
        with self.assertRaises(importer.ImportError_):
            importer.read_file(b"PK\x03\x04garbage", "bad.xlsx")
        with self.assertRaises(importer.ImportError_):
            importer.read_file(b"", "e.csv")
        importer.read_file(make_xlsx([("s", "")]), "ok.xlsx")  # 正常文件可读
        doctype = ('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]>'
                   f'<worksheet xmlns="{M}"><sheetData/></worksheet>')
        with self.assertRaises(importer.ImportError_):
            importer.read_file(make_xlsx([("s", "")], raw=doctype), "entity.xlsx")
        # 压缩炸弹：一个高度可压缩的大成员
        bomb = io.BytesIO()
        with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("xl/workbook.xml", b" " * (importer.MAX_XML_MEMBER * 4 + 10))
        self.assertLess(len(bomb.getvalue()), importer.MAX_UPLOAD)
        with self.assertRaises(importer.ImportError_):
            importer.read_file(bomb.getvalue(), "bomb.xlsx")


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ImportApiTests(unittest.TestCase):
    def test_upload_import_transform(self):
        up = api.data_upload(make_xlsx([("数据", SHEET1), ("第二页", '<row r="1"><c r="A1"><v>1</v></c></row>')], SHARED),
                             "工厂.xlsx")
        self.assertEqual([s["name"] for s in up["sheets"]], ["数据", "第二页"])
        r = api.data_import({"token": up["token"], "sheet": "数据"})
        ds = r["dataset"]
        self.assertEqual(ds["name"], "工厂 · 数据")
        self.assertEqual(ds["rows"], 4)
        self.assertIn("直径", ds["numeric"])
        with self.assertRaises(api.InputError):
            api.data_import({"token": "nope"})
        with self.assertRaises(api.InputError):
            api.data_import({"token": up["token"], "sheet": "不存在"})

        d = api.data_transform({"dataset": ds["id"], "op": "dropna", "columns": ["直径"]})["dataset"]
        self.assertEqual(d["rows"], 2)
        s = api.data_transform({"dataset": ds["id"], "op": "select", "columns": ["班次"]})["dataset"]
        self.assertEqual(s["columns"], ["班次"])
        g = api.data_transform({"dataset": ds["id"], "op": "subgroup", "size": 3})
        self.assertIn("最后一组只有 1 行", g["note"])
        np.testing.assert_array_equal(STORE.get(g["dataset"]["id"]).numeric("子组"), [1, 1, 1, 2])

        wide = api.data_upload("x1,x2,x3\n1,2,3\n4,5,6\n".encode(), "wide.csv")
        w = api.data_import({"token": wide["token"]})["dataset"]
        st = api.data_transform({"dataset": w["id"], "op": "stack", "columns": ["x1", "x2", "x3"]})["dataset"]
        long = STORE.get(st["id"])
        np.testing.assert_array_equal(long.numeric("值"), [1, 2, 3, 4, 5, 6])
        np.testing.assert_array_equal(long.numeric("子组"), [1, 1, 1, 2, 2, 2])
        self.assertEqual(long.text("来源列")[:3], ["x1", "x2", "x3"])
        for bad in ({"op": "stack", "columns": ["x1"]}, {"op": "select", "columns": ["没有"]}, {"op": "rm"}):
            with self.assertRaises(api.InputError, msg=bad):
                api.data_transform({"dataset": w["id"], **bad})


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class UploadServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = make_server(0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def post(self, path, body, ctype, extra=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        conn.request("POST", path, body=body,
                     headers={"Host": f"127.0.0.1:{self.port}", "Content-Type": ctype, **(extra or {})})
        r = conn.getresponse()
        out = r.status, json.loads(r.read() or b"{}")
        conn.close()
        return out

    def test_upload_over_http(self):
        csv_bytes = "直径\n1\n2\n".encode("gb18030")
        st, j = self.post("/api/data/upload", csv_bytes, "application/octet-stream",
                          {"X-Filename": quote("零件.csv")})
        self.assertEqual(st, 200, j)
        self.assertEqual(j["filename"], "零件.csv")
        st, j2 = self.post("/api/data/import", json.dumps({"token": j["token"]}).encode(), "application/json")
        self.assertEqual(st, 200, j2)
        self.assertEqual(j2["dataset"]["name"], "零件")
        self.assertEqual(self.post("/api/data/upload", csv_bytes, "text/csv")[0], 415)
        self.assertEqual(self.post("/api/data/upload", b"", "application/octet-stream")[0], 413)
        st, j = self.post("/api/data/upload", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1xxxx", "application/octet-stream",
                          {"X-Filename": "a.xls"})
        self.assertEqual(st, 400)
        self.assertIn(".xlsx", j["error"])
        st, _ = self.post("/api/data/upload", csv_bytes, "application/octet-stream", {"Origin": "http://evil.example"})
        self.assertEqual(st, 403)


if __name__ == "__main__":
    unittest.main()
