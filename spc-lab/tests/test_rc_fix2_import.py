"""数据导入、整理、上传的几处（g1-11、g1-12、g1-13、g1-14、g1-15、g1-18）。"""
import datetime
import http.client
import io
import json
import threading
import unittest
from collections import OrderedDict
from unittest import mock

import numpy as np

from spc_lab.studio import api, importer
from spc_lab.studio.store import STORE
from tests.fix2_js import HAVE_NODE, STATIC, extract, run

try:
    import openpyxl
except ImportError:   # pragma: no cover
    openpyxl = None


def _imp(data: bytes, name="t.csv", header=True):
    u = api.data_upload(data, name)
    return api.data_import({"token": u["token"], "sheet": u["sheets"][0]["name"], "skip": 0, "header": header, "name": "x"}), u


class RowLimit(unittest.TestCase):
    """g1-11：上限说的是数据行，列名那一行不算。"""

    def test_header_not_counted(self):
        with mock.patch.object(importer, "MAX_RAW_ROWS", 50):
            ok = "y\n" + "".join(f"{i}\n" for i in range(50))
            self.assertEqual(len(importer.read_csv(ok.encode())["sheets"][0]["rows"]), 51)
            with self.assertRaises(importer.ImportError_) as cm:
                importer.read_csv(("y\n" + "".join(f"{i}\n" for i in range(52))).encode())
            self.assertIn("不算列名", str(cm.exception))

    @unittest.skipUnless(openpyxl, "需要 openpyxl")
    def test_xlsx_header_not_counted(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["y"])
        for i in range(50):
            ws.append([i])
        buf = io.BytesIO()
        wb.save(buf)
        with mock.patch.object(importer, "MAX_RAW_ROWS", 50):
            self.assertEqual(len(importer.read_xlsx(buf.getvalue())["sheets"][0]["rows"]), 51)


class Ragged(unittest.TestCase):
    """g1-12：各行字段数不一致要提示。"""

    def test_warning_names_rows(self):
        r, _ = _imp("a,b,c\n1,2,3\n4,5\n6,7,8,9\n1,2,3\n".encode())
        w = "\n".join(r["warnings"])
        self.assertIn("字段数不一致", w)
        self.assertIn("第 3 行", w)
        self.assertIn("第 4 行", w)
        self.assertIn("C4", w)

    def test_regular_file_no_warning(self):
        r, _ = _imp("a,b\n1,2\n3,4\n".encode())
        self.assertEqual(r["warnings"], [])


@unittest.skipUnless(openpyxl, "需要 openpyxl")
class ExcelDates(unittest.TestCase):
    """g1-13：用 openpyxl 写一个真的带日期格式的 xlsx（内置格式 14 和自定义格式），导入后日期列是日期文字。"""

    def _book(self, date1904=False):
        wb = openpyxl.Workbook()
        if date1904:
            wb.epoch = openpyxl.utils.datetime.CALENDAR_MAC_1904
        ws = wb.active
        ws.append(["日期", "时刻", "时间", "x"])
        for k, (d, t) in enumerate([(datetime.date(2026, 1, 3), datetime.datetime(2026, 1, 3, 8, 30)),
                                     (datetime.date(2026, 1, 4), datetime.datetime(2026, 1, 4, 9, 0, 15))]):
            ws.append([d, t, datetime.time(7, 45), 1.5 + k])
        for row in ws.iter_rows(min_row=2):
            row[0].number_format = "mm-dd-yy"          # 内置格式 14
            row[1].number_format = "yyyy-mm-dd h:mm:ss"
            row[2].number_format = "h:mm"              # 内置格式 20
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def test_dates_read_as_dates_and_exported(self):
        r, u = _imp(self._book(), "d.xlsx")
        ds = STORE.get(r["dataset"]["id"])
        self.assertEqual(ds.text("日期"), ["2026-01-03", "2026-01-04"])
        self.assertEqual(ds.text("时刻"), ["2026-01-03 08:30:00", "2026-01-04 09:00:15"])
        self.assertEqual(ds.text("时间"), ["07:45:00", "07:45:00"])
        np.testing.assert_allclose(ds.numeric("x"), [1.5, 2.5])
        self.assertIn("按日期读入", u["note"])
        from spc_lab.studio import library
        csv_text = library.dataset_csv(ds)
        self.assertIn("2026-01-03,2026-01-03 08:30:00", csv_text)

    def test_1904_system(self):
        rows = importer.read_xlsx(self._book(date1904=True))["sheets"][0]["rows"]
        self.assertEqual(rows[1][0], "2026-01-03")

    def test_number_formats_not_dates(self):
        for code in ("0.00", "General", "#,##0", "0.00E+00", "[Red]0.00", '"kg" 0', "@"):
            self.assertFalse(importer._is_date_code(code), code)
        for code in ("yyyy-mm-dd", "mm/dd/yy", "h:mm", "[h]:mm", "d-mmm-yy", '[$-804]yyyy"年"m"月"d"日"'):
            self.assertTrue(importer._is_date_code(code), code)


class SubgroupColumn(unittest.TestCase):
    """g1-15：按固定大小加子组列不悄悄覆盖已有的“子组”列。"""

    def setUp(self):
        self.ds = STORE.add("宽表", OrderedDict(x1=np.arange(8.0), x2=np.arange(8.0) + 1), "imported").id
        st = api.data_transform({"dataset": self.ds, "op": "stack", "columns": ["x1", "x2"]})["dataset"]
        self.long = st["id"]

    def test_default_name_kept_both(self):
        r = api.data_transform({"dataset": self.long, "op": "subgroup", "size": 4})
        d = STORE.get(r["dataset"]["id"])
        self.assertIn("子组", d.columns)
        self.assertIn("子组（每4行）", d.columns)
        np.testing.assert_array_equal(d.numeric("子组"), STORE.get(self.long).numeric("子组"))
        self.assertIn("保留不动", r["note"])

    def test_explicit_name_conflict_refused(self):
        with self.assertRaises(api.InputError):
            api.data_transform({"dataset": self.long, "op": "subgroup", "size": 4, "name": "值"})

    def test_stack_value_name_conflict_refused(self):
        with self.assertRaises(api.InputError):
            api.data_transform({"dataset": self.ds, "op": "stack", "columns": ["x1", "x2"], "name": "子组"})


@unittest.skipUnless(HAVE_NODE, "需要 node")
class HeaderGuess(unittest.TestCase):
    """g1-18：每个新文件重新判断有没有列名，不沿用上一个文件的“没有列名”。"""

    def test_guess(self):
        js = extract("data.js", "function dpGuessHeader(") + """
console.log(JSON.stringify([dpGuessHeader([["w"], ["0.1"], ["0.2"]]), dpGuessHeader([["1.5"], ["2"]]),
  dpGuessHeader([["时间", "x"], ["1", "2"]]), dpGuessHeader([["这是说明行"], ["1"]]), dpGuessHeader([])]));
"""
        self.assertEqual(run(js), ["1", "0", "1", "1", "1"])
        src = (STATIC / "data.js").read_text("utf-8")
        self.assertIn('$("hasHeader").value = dpGuessHeader(', src)


class UploadTooBig(unittest.TestCase):
    """g1-14：上传超过 25 MB 的数据文件，提示说怎么导入大数据，不说“少放几张图”。"""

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

    def test_message(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        body = b"x\n" + b"1\n" * (importer.MAX_UPLOAD // 2 + 1000)
        conn.request("POST", "/api/data/upload", body=body,
                     headers={"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/octet-stream", "X-Filename": "big.csv"})
        r = conn.getresponse()
        st, j = r.status, json.loads(r.read() or b"{}")
        conn.close()
        self.assertEqual(st, 413)
        self.assertIn("拆成几个文件", j["error"])
        self.assertNotIn("图", j["error"])


if __name__ == "__main__":
    unittest.main()
