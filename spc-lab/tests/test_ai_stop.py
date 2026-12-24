"""AI 回答时的“停止”按钮（H295）：等服务回答、算长模拟时都能停；停下后对话还能接着问。"""
import threading
import time
import unittest

from tests.test_assistant import A, AssistantBase, anth_text, anth_tool


class StopTests(AssistantBase):
    def ask(self, text="比较几种控制图"):
        out = {}
        th = threading.Thread(target=lambda: out.setdefault("r", A.chat({"message": text})))
        th.start()
        return th, out

    def test_stop_while_waiting_for_service(self):
        self.ready()
        gate, called = threading.Event(), threading.Event()

        def slow(url, headers, body, timeout):
            called.set()
            gate.wait(20)
            return anth_text("晚到的回答")
        A._transport = slow
        th, out = self.ask()
        self.assertTrue(called.wait(5))
        t0 = time.time()
        self.assertTrue(A.stop()["stopping"])
        th.join(3)
        self.assertFalse(th.is_alive(), "点停止后还在等")
        self.assertLess(time.time() - t0, 2)
        self.assertTrue(out["r"]["stopped"])
        self.assertEqual(out["r"]["history"], 0)          # 这一问撤回
        gate.set()                                        # 晚到的回答不会混进对话
        time.sleep(0.3)
        self.assertEqual(A.CONV.messages, [])
        self.use([anth_text("好的")])
        r = A.chat({"message": "再问一次"})
        self.assertEqual(r["reply"], "好的")
        self.assertNotIn("stopped", r)

    def test_stop_during_long_calculation(self):
        self.ready()
        started = threading.Event()
        orig = A.run_tool

        def tool(name, args, raw_rows=False):
            from spc_lab.engine import jobctl
            started.set()
            for _ in range(400):                          # 像模拟循环那样定期检查有没有取消
                time.sleep(0.02)
                try:
                    jobctl.check()
                except jobctl.JobCancelled:
                    return False, "{}"
            return True, "{}"
        A.run_tool = tool
        try:
            self.use([anth_tool("list_datasets", {}), anth_text("不该走到这里")])
            th, out = self.ask()
            self.assertTrue(started.wait(5))
            A.stop()
            th.join(3)
        finally:
            A.run_tool = orig
        self.assertFalse(th.is_alive())
        self.assertTrue(out["r"]["stopped"])
        self.assertEqual(len(out["r"]["steps"]), 0)

    def test_stop_with_nothing_running(self):
        self.assertFalse(A.stop({})["stopping"])


if __name__ == "__main__":
    unittest.main()
