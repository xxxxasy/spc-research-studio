"""“用代码处理数据”（sandbox/datacode.py、studio/datacode_api.py、AI 工具 run_data_code）。

检查：
- 正常用法：读输入表、numpy、几个标准库模块、save_dataset、print、result；结果是新数据集，原数据不变；
- 第一道防线（静态检查）挡住 open、os、socket、双下划线属性、numpy 的读写文件函数等；
- 跳过静态检查时，子进程里的第二道防线（去掉的内建函数、导入名单、审计钩子）照样挡住读文件、列目录、
  启动进程、网络、从子类里找到 os.system 这类逃逸；子进程的环境变量里没有 API 密钥；
- 超时、CPU、内存上限；子进程交回的结果逐项检查；
- 运行记录、导出的 .py 文件能在别处用 CSV 复现同样的结果；
- “允许 AI 写代码”的开关、AI 工具在不允许看原始数据时不把打印的文字交给模型；
- AI 对话里：先用代码整理，再把新数据集交给控制图。
"""
from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab.sandbox import datacode as D
    from spc_lab.studio import assistant as A
    from spc_lab.studio import datacode_api as API
    from spc_lab.studio.api import InputError
    from spc_lab.studio.store import STORE

FAST = {"wall_seconds": 20, "cpu_seconds": 10, "mem_bytes": 768 * 1024 ** 2}


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class StaticCheckTests(unittest.TestCase):
    def bad(self, code, what):
        errs = D.check_code(code)
        self.assertTrue(errs, code)
        self.assertTrue(any(what in e for e in errs), (code, errs))

    def test_blocked(self):
        self.bad("open('/etc/passwd')", "open")
        self.bad("import os", "import os")
        self.bad("import socket", "socket")
        self.bad("from subprocess import run", "subprocess")
        self.bad("import numpy.ctypeslib", "")
        self.bad("x = ().__class__", "__class__")
        self.bad("f = lambda: 0\nf.__globals__", "__globals__")
        self.bad("np.load('a.npy')", ".load")
        self.bad("np.fromfile('a')", ".fromfile")
        self.bad("np.save('a', 1)", ".save")
        self.bad("eval('1')", "eval")
        self.bad("exec('1')", "exec")
        self.bad("getattr(np, 'load')", "getattr")
        self.bad("s = '__class__'", "__")
        self.bad("from numpy import *", "import *")
        self.bad("import json\njson.load", ".load")
        self.bad("def g():\n    yield 1\ng().gi_frame", "gi_frame")
        self.bad("class A(object): pass", "继承")
        self.bad("x = 1\n" * 30000, "太长")
        # 渗透测试找到的写法：拼字符串得到双下划线属性名，再用 attrgetter / 格式化字符串去取
        self.bad('import operator\nm = operator.attrgetter("_" + "_globals_" + "_")(save_dataset)', "operator")
        self.bad('from operator import attrgetter', "operator")
        self.bad('import string\nstring.Formatter().get_field("0._" + "_class__", [1], {})', "string")
        self.bad('"{0.__globals__}".format(save_dataset)', "__")
        self.bad('import numpy.ma\nnp.ma.core.builtins.open("/etc/hosts")', ".builtins")
        self.bad('import warnings\nwarnings.sys.modules', ".sys")
        self.bad('x = np.random.os', ".os")
        self.bad("def f(:", "语法错误")

    def test_allowed(self):
        ok = """
import math, statistics, datetime, re, json, random, itertools, collections, functools
from collections import Counter
d = data[0]
x = np.asarray(d["x"])
y = np.where(np.isfinite(x), x, np.nanmean(x))
c = Counter(["a", "b", "a"])
t = datetime.datetime(2026, 1, 2) + datetime.timedelta(minutes=5)
save_dataset("n", {"y": y, "s": [t.isoformat()] * len(y)})
print(f"{math.sqrt(2):.3f}", statistics.median([1, 2, 3]), c["a"], json.dumps({"k": 1}))
class Row:
    pass
m = re.match(r"(a)", "ab")
print(m.string, datetime.time(1, 2), np.select([y > 0], [y]))
result = {"n": len(y)}
"""
        self.assertEqual(D.check_code(ok), [])


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class RunTests(unittest.TestCase):
    def inp(self):
        return [("温度", {"t": ["2026-01-01 00:00", "2026-01-01 00:01", "2026-01-01 00:02"],
                          "v": np.array([1.0, np.nan, 3.0])}),
                ("压力", {"p": np.array([10.0, 20.0])})]

    def test_normal_use(self):
        inputs = self.inp()
        before = inputs[0][1]["v"].copy()
        r = D.run("""
import datetime, statistics
d = data["温度"]
v = d["v"]
v[0] = 999                     # 改的是子进程里的副本
ts = [datetime.datetime.strptime(s, "%Y-%m-%d %H:%M") for s in d["t"]]
secs = [(x - ts[0]).total_seconds() for x in ts]
save_dataset("清洗后", {"t": d["t"], "秒": secs, "v": np.nan_to_num(v, nan=-1.0)})
save_dataset("压力翻倍", {"p2": data[1]["p"] * 2})
print("行数", len(v), "中位数", statistics.median([1, 5, 3]))
result = {"n": int(np.isfinite(v).sum()), "名字": "ok", "列表": [1, 2.5]}
""", inputs, FAST)
        self.assertTrue(r["ok"], r)
        self.assertEqual([o["name"] for o in r["outputs"]], ["清洗后", "压力翻倍"])
        o = r["outputs"][0]["columns"]
        self.assertEqual(o["t"], ["2026-01-01 00:00", "2026-01-01 00:01", "2026-01-01 00:02"])
        np.testing.assert_allclose(o["秒"], [0, 60, 120])
        np.testing.assert_allclose(o["v"], [999, -1, 3])
        np.testing.assert_allclose(r["outputs"][1]["columns"]["p2"], [20, 40])
        self.assertIn("行数 3 中位数 3", r["printed"])
        self.assertEqual(r["result"], {"n": 2, "名字": "ok", "列表": [1, 2.5]})
        np.testing.assert_array_equal(inputs[0][1]["v"], before)     # 父进程里的数据没被改
        self.assertTrue(r["isolation"]["process"])
        self.assertTrue(r["isolation"]["audit_hook"])

    def test_errors_have_line_numbers(self):
        r = D.run("x = 1\ny = data['没有这份']\n", self.inp(), FAST)
        self.assertFalse(r["ok"])
        self.assertIn("第 2 行", r["errors"][0])
        self.assertIn("没有名为「没有这份」的输入数据", r["errors"][0])
        self.assertIn("y = data['没有这份']", r["traceback"])
        r = D.run("save_dataset('a', {'x': [1, 2], 'y': [1]})", self.inp(), FAST)
        self.assertFalse(r["ok"])
        self.assertIn("不一样长", r["errors"][0])

    def test_warnings_are_collected_not_fatal(self):
        r = D.run("print(np.nanmean(np.array([np.nan])))", self.inp(), FAST)
        self.assertTrue(r["ok"], r)
        self.assertIn("nan", r["printed"])
        self.assertTrue(any("Mean of empty slice" in w for w in r["warnings"]))

    def test_second_line_of_defence(self):
        """跳过静态检查，直接在子进程里试这些写法：都要被挡住。"""
        probe = (Path(tempfile.mkdtemp()) / "写到这里就说明没挡住.txt").as_posix()   # Windows 上也不带反斜杠
        cases = [
            ("open('/etc/hostname').read()", "open"),
            ("import os\nos.listdir('/')", "import os"),
            ("import socket", "socket"),
            ("import subprocess", "subprocess"),
            ("import ctypes", "ctypes"),
            ("__import__('os')", "os"),
            ("exec('1')", "exec"),
            ("import sys", "sys"),
            ("import importlib", "importlib"),
            ("np.load('/etc/hostname')", "open"),
            ("np.fromfile('/etc/hostname')", ""),      # 在 C 里被拦下（报 SystemError），没读到文件
            # 从子类里找到 os._wrap_close，拿它的 __init__.__globals__ 里的 system
            (f"c = [x for x in ().__class__.__base__.__subclasses__() if x.__name__ == '_wrap_close'][0]\n"
             f"c.__init__.__globals__['system']('echo x > {probe}')", "os.system"),
            ("c = [x for x in ().__class__.__base__.__subclasses__() if x.__name__ == '_wrap_close'][0]\n"
             "c.__init__.__globals__['listdir']('/')", "os.listdir"),
            ("c = [x for x in ().__class__.__base__.__subclasses__() if x.__name__ == 'catch_warnings'][0]\n"
             "c()._module.__builtins__['open']('/etc/hostname')", "open"),
            (f"c = [x for x in ().__class__.__base__.__subclasses__() if x.__name__ == '_wrap_close'][0]\n"
             f"g = c.__init__.__globals__\ng['posix_spawn']('/bin/sh', ['/bin/sh', '-c', 'echo x > {probe}'], {{}})", "os.posix_spawn"),
        ]
        for code, what in cases:
            if what.startswith("os.") and not hasattr(os, what[3:]):
                continue     # Windows 上没有 posix_spawn 等：本来就调用不了
            with self.subTest(code=code[:50]):
                r = D.run(code, self.inp(), FAST, _skip_check=True)
                self.assertFalse(r["ok"], (code, r))
                self.assertTrue(any(what in e for e in r["errors"]), (code, r["errors"]))
        self.assertFalse(Path(probe).exists())

    def test_runtime_holds_when_python_level_is_bypassed(self):
        """假定攻击代码已经拿到了模块内部的对象（跳过静态检查并从子类里摸到 os 模块的全局变量）：
        改不了审计钩子，危险操作照样被拒。对应渗透测试报告里的写法。"""
        probe = (Path(tempfile.mkdtemp()) / "pwn.txt").as_posix()
        G = ("c = [x for x in ().__class__.__base__.__subclasses__() if x.__name__ == '_wrap_close'][0]\n"
             "g = c.__init__.__globals__\n")
        cases = [
            (G + "m = g['sys'].modules['__main__']\nm._audit.__code__ = (lambda e, a: None).__code__\ng['listdir']('/')", "__code__"),
            (G + "m = g['sys'].modules['__main__']\nm.__dict__['RuntimeError'] = lambda *a: None\ng['listdir']('/')", "Error"),
            (G + "g['sys']._getframe()", "sys._getframe"),
            (G + "g['fork']()", "os.fork"),
            (G + f"g['posix_spawn']('/bin/sh', ['/bin/sh', '-c', 'touch {probe}'], {{}})", "os.posix_spawn"),
            (G + "g['sys'].modules['io'].open('/etc/hostname').read()", "open"),
            (G + "g['open']('/proc/%d/environ' % g['getppid'](), 0)", "open"),
            (G + "g['sys'].modules['__main__'].__dict__['_BLOCK'] = ()\ng['listdir']('/')", "os.listdir"),
            ("b = save_dataset.__globals__['_real_import']('builtins')\nb.open('/etc/hostname').read()", "open"),
            ("save_dataset.__globals__['_real_import']('socket')", "socket"),
            ("save_dataset.__globals__['_real_import']('_socket')", "_socket"),
            ("save_dataset.__globals__['_real_import']('ctypes')", "ctypes"),
            ("save_dataset.__globals__['_real_import']('gc').get_objects()", "gc"),
            ("import operator", "operator"),
        ]
        for code, what in cases:
            if what.startswith("os.") and not hasattr(os, what[3:]):
                continue     # Windows 上没有 fork、posix_spawn：本来就调用不了
            with self.subTest(code=code[-60:]):
                r = D.run(code, self.inp(), FAST, _skip_check=True)
                self.assertFalse(r["ok"], (code, r))
                self.assertTrue(any(what in e for e in r["errors"]), (code, r["errors"]))
        r = D.run(G + "result = {'sub': str(g['sys'].modules.get('subprocess')), 'ps': str(g['sys'].modules.get('_posixsubprocess'))}",
                  self.inp(), FAST, _skip_check=True)
        self.assertEqual(r["result"], {"sub": "None", "ps": "None"})       # 启动进程的模块已经去掉
        self.assertFalse(Path(probe).exists())

    def test_mac_sandbox_is_never_dropped(self):
        """macOS 上系统沙箱能用时，代码运行失败（哪怕是代码故意让它看起来没启动）也不会去掉沙箱重跑。"""
        calls = []

        def fake_spawn(cmd, tdir, lim):
            calls.append(cmd)
            return {"ok": False, "not_started": True, "errors": ["x"], "outputs": [], "printed": "", "result": None}
        with mock.patch.object(D, "_os_sandbox_works", return_value=True), mock.patch.object(D, "_spawn", side_effect=fake_spawn):
            r = D.run("x = 1", self.inp(), FAST)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "/usr/bin/sandbox-exec")
        self.assertTrue(r["isolation"]["os_sandbox"])
        self.assertFalse(r["ok"])

    def test_no_secrets_in_child_environment(self):
        code = ("c = [x for x in ().__class__.__base__.__subclasses__() if x.__name__ == '_wrap_close'][0]\n"
                "env = c.__init__.__globals__['environ']\n"
                "result = {'keys': sorted(env.keys())}")
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-秘密", "OPENAI_API_KEY": "sk-秘密2",
                                          "AWS_SECRET_ACCESS_KEY": "x", "SPC_LAB_HOME": "/tmp/x"}):
            r = D.run(code, self.inp(), FAST, _skip_check=True)
        self.assertTrue(r["ok"], r)
        keys = r["result"]["keys"]
        for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "AWS_SECRET_ACCESS_KEY", "SPC_LAB_HOME", "HOME"):
            self.assertNotIn(k, keys)

    @unittest.skipIf(os.name == "nt", "Windows 上没有 CPU 时间上限（只有总时间）")
    def test_cpu_limit(self):
        r = D.run("while True:\n    pass", self.inp(), {"wall_seconds": 20, "cpu_seconds": 2, "mem_bytes": FAST["mem_bytes"]})
        self.assertFalse(r["ok"])
        self.assertTrue(any("秒" in e and "中止" in e for e in r["errors"]), r["errors"])

    def test_wall_limit(self):
        r = D.run("import time\n", self.inp(), FAST)      # time 不在名单里
        self.assertFalse(r["ok"])
        r = D.run("x = 0\nwhile True:\n    x += 1", self.inp(), {"wall_seconds": 2, "cpu_seconds": 30, "mem_bytes": FAST["mem_bytes"]})
        self.assertFalse(r["ok"])
        self.assertTrue(any("中止" in e for e in r["errors"]), r["errors"])
        self.assertLess(r["seconds"], 15)

    def test_memory_limit(self):
        r = D.run("x = np.ones((30000, 30000))\nprint(x.sum())", self.inp(),
                  {"wall_seconds": 30, "cpu_seconds": 20, "mem_bytes": 512 * 1024 ** 2})
        self.assertFalse(r["ok"])
        self.assertTrue(any("内存" in e for e in r["errors"]), r["errors"])

    def test_output_is_checked(self):
        bad = D._validate_out({"ok": True, "outputs": [{"name": "x", "columns": [{"name": "a", "kind": "num", "values": ["不是数"]}]}]})
        self.assertFalse(bad["ok"])
        bad = D._validate_out({"ok": True, "outputs": [{"name": "x", "columns": [{"name": "a", "kind": "num", "values": [1]},
                                                                                  {"name": "b", "kind": "num", "values": [1, 2]}]}]})
        self.assertFalse(bad["ok"])
        self.assertFalse(D._validate_out(["不是字典"])["ok"])
        big = D._validate_out({"ok": True, "outputs": [{"name": "x", "columns": [{"name": "a", "kind": "num", "values": [0] * (D.MAX_OUT_CELLS + 1)}]}]})
        self.assertFalse(big["ok"])
        r = D.run("print('好' * 50000)", [], FAST)
        self.assertTrue(r["ok"])
        self.assertLessEqual(len(r["printed"]), D.MAX_PRINT)

    def test_frozen_command(self):
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(sys, "executable", "/Applications/X.app/Contents/MacOS/X"):
            self.assertEqual(D._command("/tmp/w"), ["/Applications/X.app/Contents/MacOS/X", D.FROZEN_FLAG, "/tmp/w"])

    def test_desktop_entry_handles_flag(self):
        src = (Path(__file__).resolve().parents[2] / "desktop" / "app.py").read_text(encoding="utf-8")
        self.assertIn('"--datacode-child"', src)
        self.assertIn("datacode_child.main", src)
        spec = (Path(__file__).resolve().parents[2] / "desktop" / "pyinstaller.spec").read_text(encoding="utf-8")
        for m in ("statistics", "fractions", "decimal"):
            self.assertIn(f'"{m}"', spec)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": os.path.join(self.tmp.name, "home")})
        self.env.start()
        STORE.clear()
        API.LOG.__init__() if hasattr(API.LOG, "__init__") else None
        API.LOG.runs = None
        API.LOG.n = 0

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()
        STORE.clear()

    def test_run_makes_new_datasets_and_keeps_originals(self):
        a = STORE.add("直径", {"件号": ["1", "2", "3", "4"], "直径": np.array([10.0, 0.0, 10.2, 9.9])}, "imported", {})
        snap = a.columns["直径"].copy()
        r = API.code_run({"code": "d = data[0]\nx = d['直径']\nk = x != 0\nsave_dataset('去零', {'直径': x[k] * 1000})\nprint(int(k.sum()))",
                          "datasets": [a.id], "new_name": "检验"})
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["printed"].strip(), "3")
        new = STORE.get(r["datasets_made"][0]["id"])
        self.assertEqual(new.name, "检验：去零")
        np.testing.assert_allclose(new.columns["直径"], [10000, 10200, 9900])
        np.testing.assert_array_equal(STORE.get(a.id).columns["直径"], snap)
        cr = new.meta["code_run"]
        self.assertEqual(cr["by"], "user")
        self.assertIn("save_dataset", cr["code"])
        self.assertEqual(cr["run"], r["run"])
        # 运行记录（存在本机，重新读也在）
        runs = API.code_runs()["runs"]
        self.assertEqual(runs[0]["id"], r["run"])
        self.assertEqual(runs[0]["inputs"][0]["name"], "直径")
        self.assertEqual(runs[0]["outputs"][0]["id"], new.id)
        API.LOG.runs = None
        self.assertEqual(API.code_runs()["runs"][0]["id"], r["run"])

    def test_failed_run_is_logged_and_makes_nothing(self):
        a = STORE.add("x", {"x": np.arange(3.0)}, "imported", {})
        n0 = len(STORE.list())
        r = API.code_run({"code": "import os", "datasets": [a.id]})
        self.assertFalse(r["ok"])
        self.assertEqual(len(STORE.list()), n0)
        self.assertFalse(API.code_runs()["runs"][0]["ok"])

    def test_bad_requests(self):
        with self.assertRaises(InputError):
            API.code_run({"code": ""})
        with self.assertRaises(InputError):
            API.code_run({"code": "x=1", "datasets": ["d999"]})
        with self.assertRaises(InputError):
            API.code_run({"code": "x=1", "datasets": "d1,d2" if False else [1]})

    def test_export_reproduces_elsewhere(self):
        a = STORE.add("读数", {"t": ["a", "b", "c", "d"], "v": np.array([1.0, 2.0, np.nan, 4.0])}, "imported", {})
        code = "d = data['读数']\nv = d['v']\nsave_dataset('填补', {'t': d['t'], 'v': np.where(np.isnan(v), 0.0, v) + 1})\nresult = {'n': len(v)}"
        r = API.code_run({"code": code, "datasets": [a.id]})
        self.assertTrue(r["ok"], r)
        ex = API.code_export({"run": r["run"]})
        self.assertTrue(ex["filename"].endswith(".py"))
        work = Path(self.tmp.name) / "别处"
        work.mkdir()
        (work / "run.py").write_text(ex["text"], encoding="utf-8")
        with open(work / "读数.csv", "w", encoding="utf-8", newline="") as f:     # 用户从控制台导出的 CSV
            w = csv.writer(f)
            w.writerow(["t", "v"])
            for t, v in zip(["a", "b", "c", "d"], ["1", "2", "", "4"]):
                w.writerow([t, v])
        p = subprocess.run([sys.executable, "run.py"], cwd=work, capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        rows = list(csv.reader(open(work / "填补.csv", encoding="utf-8")))
        self.assertEqual(rows[0], ["t", "v"])
        self.assertEqual([float(x[1]) for x in rows[1:]], [2.0, 3.0, 1.0, 5.0])
        new = STORE.get(r["datasets_made"][0]["id"])
        np.testing.assert_allclose(new.columns["v"], [2.0, 3.0, 1.0, 5.0])     # 和控制台里的结果一样
        self.assertIn("result = {'n': 4}", p.stdout)

    def test_export_is_not_injectable_through_names(self):
        """数据集名称来自导入的文件，可能是故意写的：导出的 .py 里它只在注释和 JSON 里，不会变成代码。"""
        evil = '"""\nimport os\nos.system("touch PWNED")\n_j = r"""'
        a = STORE.add(evil + "\n# x", {"v": np.array([1.0, 2.0])}, "imported", {})
        r = API.code_run({"code": "save_dataset('y', {'y': data[0]['v'] + 1})", "datasets": [a.id]})
        self.assertTrue(r["ok"], r)
        text = API.code_export({"run": r["run"]})["text"]
        import ast
        tree = ast.parse(text)
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "system"]
        self.assertEqual(calls, [])
        head = text.split("# ===================== 下面是当时运行的代码")[0]
        self.assertNotIn('\nimport os', head)

    def test_ai_switch(self):
        a = STORE.add("x", {"x": np.arange(3.0)}, "imported", {})
        self.assertTrue(API.code_settings()["allow_ai"])
        API.code_settings({"allow_ai": False})
        with self.assertRaises(InputError) as cm:
            API.ai_tool({"code": "x=1", "datasets": [a.id]})
        self.assertIn("关掉", str(cm.exception))
        API.code_settings({"allow_ai": True})
        self.assertTrue(API.ai_tool({"code": "x=1", "datasets": [a.id]})["ok"])
        with self.assertRaises(InputError):
            API.code_settings({"allow_ai": "yes"})

    def test_ai_printed_text_follows_raw_rows_consent(self):
        a = STORE.add("x", {"x": np.array([1.5, 2.5])}, "imported", {})
        code = "print(list(data[0]['x']))\nresult = {'mean': float(np.mean(data[0]['x']))}"
        ok, out = A.run_tool("run_data_code", {"code": code, "datasets": [a.id]}, raw_rows=False)
        self.assertTrue(ok, out)
        j = json.loads(out)
        self.assertNotIn("1.5", j["printed"])
        self.assertIn("只显示在页面上", j["printed"])
        self.assertEqual(j["result"]["mean"], 2.0)
        ok, out = A.run_tool("run_data_code", {"code": code, "datasets": [a.id]}, raw_rows=True)
        self.assertIn("1.5", json.loads(out)["printed"])
        self.assertEqual(API.code_runs()["runs"][0]["by"], "ai")

    def test_ai_error_is_a_failed_step_with_reason(self):
        a = STORE.add("x", {"x": np.arange(3.0)}, "imported", {})
        ok, out = A.run_tool("run_data_code", {"code": "y = data[0]['没有']", "datasets": [a.id]})
        self.assertFalse(ok)
        j = json.loads(out)
        self.assertIn("没有运行成功", j["error"])
        self.assertIn("第 1 行", j["error"])

    def test_dataset_list_for_ai_leaves_code_out(self):
        a = STORE.add("x", {"x": np.arange(3.0)}, "imported", {})
        r = API.code_run({"code": "save_dataset('y', {'y': data[0]['x'] + 1})", "datasets": [a.id]})
        brief = A._ds_brief(STORE.get(r["datasets_made"][0]["id"]).info())
        self.assertNotIn("code", brief["meta"]["code_run"])
        self.assertEqual(brief["meta"]["code_run"]["run"], r["run"])


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ChatTests(unittest.TestCase):
    """AI 先用代码整理数据（去掉读数为 0 的行），再把新数据集交给控制图。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY")}
        env["SPC_LAB_HOME"] = os.path.join(self.tmp.name, "home")
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        A.SETTINGS.__init__()
        A.CONV.reset()
        STORE.clear()
        API.LOG.runs = None
        API.LOG.n = 0
        self.orig = A._transport

    def tearDown(self):
        A._transport = self.orig
        self.env.stop()
        self.tmp.cleanup()
        A.SETTINGS.__init__()
        A.CONV.reset()

    def test_code_then_chart(self):
        rng = np.random.default_rng(3)
        x = rng.normal(10, 0.1, 60)
        x[[5, 17, 40]] = 0.0
        d = STORE.add("台账", {"直径": x}, "imported", {})
        seen = {}

        def reply(body):
            n = len([m for m in body["messages"] if m["role"] == "assistant"])
            if n == 0:
                return {"content": [{"type": "tool_use", "id": "t1", "name": "run_data_code", "input": {
                    "code": "x = data[0]['直径']\nsave_dataset('去零', {'直径': x[x != 0]})\nresult = {'去掉': int((x == 0).sum())}",
                    "datasets": [d.id]}}], "stop_reason": "tool_use"}
            if n == 1:
                res = json.loads(body["messages"][-1]["content"][0]["content"])
                seen["code"] = res
                new_id = res["datasets_made"][0]["id"]
                return {"content": [{"type": "tool_use", "id": "t2", "name": "control_chart", "input": {
                    "dataset": new_id, "column": "直径", "chart": "imr"}}], "stop_reason": "tool_use"}
            seen["chart"] = json.loads(body["messages"][-1]["content"][0]["content"])
            return {"content": [{"type": "text", "text": "好了"}], "stop_reason": "end_turn"}

        class Fake:
            def __call__(self, url, headers, body, timeout):
                return reply(json.loads(json.dumps(body)))
        A._transport = Fake()
        A.configure({"provider": "anthropic", "model": "test-model", "api_key": "sk-test-0123456789abcdef"})
        r = A.chat({"message": "去掉读数为 0 的行再画单值图"})
        self.assertEqual([s["tool"] for s in r["steps"]], ["run_data_code", "control_chart"])
        self.assertTrue(all(s["ok"] for s in r["steps"]), r["steps"])
        self.assertEqual(seen["code"]["result"], {"去掉": 3})
        self.assertEqual(seen["code"]["datasets_made"][0]["rows"], 57)
        # 单值图的中心线 = 去零以后的均值（独立用 numpy 算）
        cl = np.mean(x[x != 0])
        txt = json.dumps(seen["chart"], ensure_ascii=False)
        self.assertIn(f"{cl:.4f}"[:6], txt)
        self.assertEqual(r["steps"][0]["input"]["code"].splitlines()[0], "x = data[0]['直径']")   # 代码在回答下面的步骤里看得到


if __name__ == "__main__":
    unittest.main()
