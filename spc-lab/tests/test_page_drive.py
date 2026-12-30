"""AI 操作页面（page_drive.py）：参数清单补默认值、取值检查、把动作交给窗口、取回页面那次的结果；
本机 AI 程序接口（/api/agent/*）和本机工具接口（mcp_server.py）。

真实浏览器里的自动填表、点运行在 tests_e2e/test_g4_ai_drives_pages.py 里测；这里用一个“假窗口”线程代替网页：
它像网页一样问 /api/drive/next，再像页面点运行那样带着动作编号调页面自己的接口，最后报告做完。"""
import io
import json
import os
import stat
import threading
import time
import unittest
import urllib.request

from tests.test_assistant import A, AssistantBase, anth_text, anth_tool, KEY  # noqa: F401
from spc_lab.studio import page_drive as PD, mcp_server
from spc_lab.studio.server import make_server
from spc_lab.studio.store import STORE

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http(port, path, body, headers=None, timeout=60):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method="POST", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with OPENER.open(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


class ResolveTests(unittest.TestCase):
    def test_user_values_win_and_defaults_are_listed(self):
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "x", "chart": "ewma", "lam": 0.1})
        self.assertEqual(r["params"]["lam"], 0.1)
        self.assertEqual(r["params"]["L"], 3.0)
        names = [u["name"] for u in r["defaults_used"]]
        self.assertIn("L", names)
        self.assertIn("rules", names)
        self.assertNotIn("lam", names)          # 用户说了的不算默认值
        self.assertNotIn("k", names)            # 和 EWMA 无关的参数不提
        self.assertEqual(r["warnings"], [])

    def test_impossible_value_is_refused(self):
        with self.assertRaises(PD.PageInputError) as c:
            PD.resolve("control_chart", {"dataset": "d1", "column": "x", "chart": "ewma", "lam": 1.5})
        self.assertIn("没法计算", str(c.exception))
        with self.assertRaises(PD.PageInputError):
            PD.resolve("run_path_demo", {"charts": [{"type": "ewma", "lambda": 0}]})
        with self.assertRaises(PD.PageInputError):
            PD.resolve("simulate_dataset", {"sd": 0})

    def test_unusual_but_computable_value_runs_with_warning(self):
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "x", "chart": "ewma", "lam": 0.6})
        self.assertEqual(r["params"]["lam"], 0.6)
        self.assertTrue(any("超出常用范围" in w for w in r["warnings"]))

    def test_path_defaults(self):
        r = PD.resolve("run_path_demo", {"charts": [{"type": "ewma", "lambda": 0.2}, {"type": "cusum"}], "target_arl0": 500})
        p = r["params"]
        self.assertEqual(p["target_arl0"], 500)
        self.assertEqual(p["seed"], 20261212)
        self.assertEqual(p["charts"][1]["k"], 0.5)
        names = [u["name"] for u in r["defaults_used"]]
        self.assertIn("charts[1].k", names)
        self.assertIn("seed", names)
        self.assertNotIn("target_arl0", names)

    def test_drivable(self):
        self.assertIsNone(PD.drivable("control_chart", PD.resolve("control_chart", {"chart": "ewma", "dataset": "d1", "column": "x"})["params"]))
        # 质量控制图页下拉框里的图都能在页面上画（t2 以前在后台算）；页面上没有的选项照旧在后台算
        self.assertIsNone(PD.drivable("control_chart", {"chart": "t2", "dataset": "d1", "columns": ["a", "b"], "size": 5}))
        self.assertIn("三个选项", PD.drivable("control_chart", {"chart": "pareto", "dataset": "d1", "other_after": 0.8}))
        # 多元过程、控制图库的方法现在能在页面上填（page_specs/g_sim 组补全）；页面上没有的“校准重复次数”仍在后台算
        self.assertIsNone(PD.drivable("run_path_demo", {"process": {"dim": 3}, "charts": [{"type": "library", "method": "mewma"}]}))
        self.assertIn("校准重复次数", PD.drivable("run_path_demo", {"n_cal": 500, "charts": []}))
        self.assertIn("没有这些故障设置", PD.drivable("simulate_dataset", {"fault": {"type": "mean_shift", "bogus": 1}}))

    def test_catalog_lists_every_page_param(self):
        t = PD.catalog_text()
        for name in ("lam", "L", "fault.tau", "target_arl0", "length"):
            self.assertIn(name, t)


class FakeWindow:
    """代替网页：取动作，像页面那样带编号调接口，报告做完。"""

    def __init__(self, port, broken=False):
        self.port, self.broken = port, broken
        self.stop = False
        self.seen = []
        self.th = threading.Thread(target=self.loop, daemon=True)
        self.th.start()

    def loop(self):
        while not self.stop:
            code, r = http(self.port, "/api/drive/next", {"wait": 1})
            act = r.get("action") if code == 200 else None
            if not act:
                continue
            self.seen.append(act)
            p, hdr = act["params"], {PD.DRIVE_HEADER: act["id"]}
            ok, err = True, ""
            if self.broken:
                ok, err = False, "页面上找不到输入框"
                http(self.port, "/api/drive/done", {"id": act["id"], "ok": False, "unsupported": True, "error": err})
                continue
            if act["tool"] == "control_chart":
                req = {k: p[k] for k in ("dataset", "chart", "column", "rules", "limits_from") if k in p}
                if p["chart"] == "ewma":
                    req.update(lam=p["lam"], L=p["L"])
                code, res = http(self.port, "/api/stats/chart", req, hdr)
                ok, err = code == 200, res.get("error", "")
            elif act["tool"] == "simulate_dataset":
                req = {k: p[k] for k in ("fault", "length", "mean", "sd", "seed") if k in p}
                req["process"] = {"model": "iid", "noise": "normal", "dim": 1}
                code, res = http(self.port, "/api/data/simulate", req, hdr)
                ok, err = code == 200, res.get("error", "")
            elif act["tool"] == "run_path_demo":
                req = {k: p[k] for k in ("process", "fault", "charts", "length", "seed", "target_arl0")}
                req["n_cal"] = 300   # 测试里算快一点（网页没有这个框；这里只测服务器的来回）
                code, j = http(self.port, "/api/jobs/start", {"kind": "path", "payload": req}, hdr)
                jid = j.get("job_id")
                for _ in range(600):
                    code, st = http(self.port, "/api/jobs/status", {"job_id": jid})
                    if st.get("state") in ("done", "error", "cancelled"):
                        break
                    time.sleep(0.1)
                ok, err = st.get("state") == "done", st.get("error", "")
            http(self.port, "/api/drive/done", {"id": act["id"], "ok": ok, "error": err})


class DriveBase(AssistantBase):
    def setUp(self):
        super().setUp()
        os.environ["SPC_LAB_NO_LAUNCH_TOKEN"] = "1"
        self.httpd = make_server(0)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        PD.STATE.__init__()
        self.win = None

    def tearDown(self):
        if self.win:
            self.win.stop = True
            self.win.th.join(5)
        self.httpd.shutdown()
        self.httpd.server_close()
        PD.agent_enable(None, None, False)
        super().tearDown()

    def window(self, **kw):
        self.win = FakeWindow(self.port, **kw)
        for _ in range(50):
            if PD.window_open():
                return self.win
            time.sleep(0.05)
        raise AssertionError("假窗口没有开始取动作")

    def data(self):
        code, r = http(self.port, "/api/data/simulate", {"fault": {"type": "mean_shift", "delta": 2, "tau": 101},
                                                          "length": 160, "seed": 5})
        self.assertEqual(code, 200, r)
        return r["dataset"]["id"]


class ChatOnPageTests(DriveBase):
    def test_chart_runs_on_page_and_reports_defaults(self):
        self.ready()
        ds = self.data()
        self.window()
        fake = self.use([anth_tool("control_chart", {"dataset": ds, "column": "x", "chart": "ewma", "lam": 0.1}),
                         anth_text("画好了")])
        r = A.chat({"message": "画 EWMA 图，λ 取 0.1", "drive": True})
        st = r["steps"][0]
        self.assertTrue(st["ok"], st)
        self.assertTrue(st["page"]["on_page"])
        self.assertIn("质量控制图", st["page"]["line"])
        self.assertIn("λ=0.1", st["page"]["line"])
        self.assertIn("L=3", st["page"]["line"])
        self.assertIn("第一次报警", st["page"]["line"])
        self.assertIn("EWMA 控制限宽度 L 3", st["page"]["defaults"])
        act = self.win.seen[0]
        self.assertEqual(act["params"]["lam"], 0.1)
        # 交给模型的结果：页面那一次的结果 + 用了哪些默认值
        sent = json.loads(fake.calls[1]["body"]["messages"][-1]["content"][0]["content"])
        self.assertTrue(sent["on_page"])
        self.assertIn("L", [u["name"] for u in sent["defaults_used"]])
        self.assertEqual(sent["used_settings"]["lam"], 0.1)
        self.assertIn("first_alarm_point", sent)
        # 系统提示里有页面参数清单
        self.assertIn("页面操作（重要）", json.dumps(fake.calls[0]["body"]["system"], ensure_ascii=False))

    def test_simulate_and_path_run_on_page(self):
        self.ready()
        self.window()
        self.use([anth_tool("simulate_dataset", {"length": 120, "fault": {"type": "mean_shift", "delta": 1.5, "tau": 61}}),
                  anth_tool("run_path_demo", {"charts": [{"type": "cusum", "k": 0.75}], "length": 200,
                                              "fault": {"type": "mean_shift", "delta": 1.5, "tau": 81}}, tid="t2"),
                  anth_text("好了")])
        r = A.chat({"message": "生成数据再跑一条路径", "drive": True})
        s1, s2 = r["steps"]
        self.assertTrue(s1["page"]["on_page"], s1)
        self.assertIn("120 行", s1["page"]["line"])
        self.assertTrue(any(d["rows"] == 120 for d in STORE.list()))
        self.assertTrue(s2["page"]["on_page"], s2)
        self.assertIn("单条路径", s2["page"]["line"])
        self.assertIn("目标在控 ARL₀ 370", s2["page"]["defaults"])

    def test_impossible_value_does_not_run(self):
        self.ready()
        ds = self.data()
        self.window()
        self.use([anth_tool("control_chart", {"dataset": ds, "column": "x", "chart": "ewma", "lam": 1.2}), anth_text("不行")])
        r = A.chat({"message": "λ 取 1.2", "drive": True})
        st = r["steps"][0]
        self.assertFalse(st["ok"])
        self.assertTrue(st["page"]["not_run"])
        self.assertEqual(self.win.seen, [])     # 根本没交给页面

    def test_without_window_runs_in_background_and_says_so(self):
        self.ready()
        ds = self.data()
        self.use([anth_tool("control_chart", {"dataset": ds, "column": "x", "chart": "ewma"}), anth_text("好")])
        r = A.chat({"message": "画 EWMA", "drive": True})
        st = r["steps"][0]
        self.assertTrue(st["ok"], st)
        self.assertFalse(st["page"]["on_page"])
        self.assertIn("控制台窗口没有打开", st["page"]["line"])
        self.assertIn("EWMA 平滑系数 λ 0.2", st["page"]["defaults"])

    def test_page_cannot_fill_falls_back(self):
        self.ready()
        ds = self.data()
        self.window(broken=True)
        self.use([anth_tool("control_chart", {"dataset": ds, "column": "x", "chart": "imr"}), anth_text("好")])
        r = A.chat({"message": "画 I-MR", "drive": True})
        st = r["steps"][0]
        self.assertTrue(st["ok"])
        self.assertFalse(st["page"]["on_page"])
        self.assertIn("找不到输入框", st["page"]["reason"])

    def test_window_that_stops_reporting_is_not_waited_for(self):
        """窗口取走动作后关了或刷新了（不再报“还在做”）：不一直等，改在后台算并写明原因。"""
        self.ready()
        ds = self.data()
        taken = []

        def vanish():
            while not taken:
                code, r = http(self.port, "/api/drive/next", {"wait": 1})
                if code == 200 and r.get("action"):
                    taken.append(r["action"])      # 取走以后就没了（不做、不报）
        th = threading.Thread(target=vanish, daemon=True)
        th.start()
        old = PD.BEAT_TIMEOUT
        PD.BEAT_TIMEOUT = 1.5
        try:
            self.use([anth_tool("control_chart", {"dataset": ds, "column": "x", "chart": "imr"}), anth_text("好")])
            t0 = time.time()
            r = A.chat({"message": "画 I-MR", "drive": True})
        finally:
            PD.BEAT_TIMEOUT = old
        st = r["steps"][0]
        self.assertTrue(taken)
        self.assertLess(time.time() - t0, 30)
        self.assertFalse(st["page"]["on_page"])
        self.assertIn("没有做完这一步", st["page"]["reason"])

    def test_old_clients_unchanged(self):
        """没带 drive 的调用（旧网页、脚本）照旧在后台算，结果里没有页面信息。"""
        self.ready()
        ds = self.data()
        self.use([anth_tool("control_chart", {"dataset": ds, "column": "x", "chart": "imr"}), anth_text("好")])
        r = A.chat({"message": "画 I-MR"})
        self.assertNotIn("page", r["steps"][0])


class AgentTests(DriveBase):
    def test_token_file_and_access(self):
        code, r = http(self.port, "/api/agent/call", {"tool": "list_datasets", "args": {}})
        self.assertEqual(code, 401)
        code, st = http(self.port, "/api/agent/enable", {"on": True, "remember": True})
        self.assertEqual(code, 200, st)
        self.assertTrue(st["enabled"])
        f = PD.agent_file()
        acc = json.loads(f.read_text())
        self.assertEqual(acc["port"], self.port)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
        auth = {"Authorization": "Bearer " + acc["token"]}
        self.assertEqual(http(self.port, "/api/agent/call", {"tool": "list_datasets", "args": {}},
                              {"Authorization": "Bearer wrong"})[0], 401)
        code, r = http(self.port, "/api/agent/call", {"tool": "list_datasets", "args": {}}, auth)
        self.assertEqual(code, 200, r)
        self.assertTrue(r["ok"])
        code, r = http(self.port, "/api/agent/call", {"tool": "request_delete_datasets", "args": {}}, auth)
        self.assertFalse(r["ok"])                # 删除不开放
        code, tools = http(self.port, "/api/agent/tools", {}, auth)
        self.assertEqual({t["name"] for t in tools["tools"]}, set(PD.AGENT_TOOLS))
        # 页面工具：窗口开着时在页面上做
        ds = self.data()
        self.window()
        code, r = http(self.port, "/api/agent/call", {"tool": "control_chart",
                                                      "args": {"dataset": ds, "column": "x", "chart": "ewma", "lam": 0.15}}, auth)
        self.assertTrue(r["ok"], r)
        self.assertIn("质量控制图", r["text"])
        self.assertIn("λ=0.15", r["text"])
        self.assertIn("没指定的参数按页面默认值", r["text"])
        self.assertEqual(self.win.seen[-1]["source"], "agent")
        # λ 没法算：不运行
        code, r = http(self.port, "/api/agent/call", {"tool": "control_chart",
                                                      "args": {"dataset": ds, "column": "x", "chart": "ewma", "lam": 3}}, auth)
        self.assertFalse(r["ok"])
        self.assertIn("没法计算", r["text"])
        # 关掉：令牌作废、文件删掉
        http(self.port, "/api/agent/enable", {"on": False, "remember": False})
        self.assertFalse(f.exists())
        self.assertEqual(http(self.port, "/api/agent/call", {"tool": "list_datasets", "args": {}}, auth)[0], 401)

    def test_browser_cannot_use_agent_routes_without_token(self):
        code, _ = http(self.port, "/api/agent/tools", {})
        self.assertEqual(code, 401)


class McpTests(DriveBase):
    def run_mcp(self, msgs):
        out = io.StringIO()
        mcp_server.main(io.StringIO("".join(json.dumps(m) + "\n" for m in msgs)), out)
        return [json.loads(x) for x in out.getvalue().splitlines()]

    def test_protocol_without_console(self):
        r = self.run_mcp([{"jsonrpc": "2.0", "id": 1, "method": "initialize",
                           "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}}},
                          {"jsonrpc": "2.0", "method": "notifications/initialized"},
                          {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                          {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_datasets", "arguments": {}}},
                          {"jsonrpc": "2.0", "id": 4, "method": "nope"}])
        self.assertEqual([m["id"] for m in r], [1, 2, 3, 4])
        self.assertEqual(r[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertIn("tools", r[0]["result"]["capabilities"])
        self.assertIn("control_chart", [t["name"] for t in r[1]["result"]["tools"]])
        self.assertTrue(r[2]["result"]["isError"])
        self.assertIn("没有连上", r[2]["result"]["content"][0]["text"])
        self.assertEqual(r[3]["error"]["code"], -32601)

    def test_tools_call_through_console(self):
        http(self.port, "/api/agent/enable", {"on": True, "remember": False})
        ds = self.data()
        self.window()
        r = self.run_mcp([{"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                          {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                           "params": {"name": "control_chart", "arguments": {"dataset": ds, "column": "x", "chart": "imr"}}}])
        self.assertEqual(len(r[0]["result"]["tools"]), len(PD.AGENT_TOOLS))
        res = r[1]["result"]
        self.assertFalse(res["isError"], res)
        self.assertIn("I-MR 图（单值-移动极差）", res["content"][0]["text"])
        self.assertLess(len(res["content"][0]["text"]), 20000)


if __name__ == "__main__":
    unittest.main()
