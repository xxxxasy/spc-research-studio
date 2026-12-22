"""因果图：点边上的系数数字就地修改（不用先点起点再点终点）。

在 node 里用 test_panels.py 的小假 DOM 跑 common.js 和 causal.js：点系数标签 → 小输入框出现、带当前值；
输入 0.8 回车 → 边的系数变为 0.8、标签同步；Esc 取消；无效输入被拒绝；↑↓ 每次 ±0.1；
连边模式下（甚至已选了起点时）点标签也能改；失焦保存；改滞后、删除；平稳性警告；
原有的“再点一次同一个变量就取消这次连边”照旧。"""
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_panels import FAKE_DOM, HAVE_NODE, STATIC, run_node  # noqa: E402


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


class CausalInlineStaticTests(unittest.TestCase):
    def test_label_and_inline_editor_present(self):
        js = read("causal.js")
        for need in ('class: "cedge clabel"', '"点击修改系数"', "function openInline(", "function saveInline(",
                     "function cancelInline(", "function labelClick(", "function setEdge(", "function deleteEdge(",
                     "function edgeEditError(", 'addEventListener("dblclick"', 'id: "causalInline"'):
            self.assertIn(need, js)
        # 下方的完整编辑框保留，并和就地编辑共用改边 / 删边的函数
        editor = js[js.index("function showEdgeEditor("):js.index("// 改边 / 删边")]
        self.assertIn("setEdge(i, c, k)", editor)
        self.assertIn("deleteEdge(i)", editor)

    def test_i18n_strings(self):
        i18n = read("i18n.js")
        for zh in ("点击修改系数", "非线性关系：点击查看", "删除这条边", "已取消修改。"):
            self.assertIn(f'"{zh}"', i18n)

    @unittest.skipUnless(HAVE_NODE, "需要 node")
    def test_node_check(self):
        for name in ("causal.js", "i18n.js"):
            r = subprocess.run(["node", "--check", str(STATIC / name)], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, name + r.stderr)


SCENARIO = r"""
vm.runInThisContext(fs.readFileSync(dir + "/causal.js", "utf8"), { filename: "causal.js" });
// 假后端：滞后边系数绝对值 ≥ 1 时给出平稳性警告
const fetch0 = global.fetch;
global.fetch = (url, opt) => fetch0(url, opt).then(res => {
  if (url !== "/api/causal/from_graph") return res;
  return res.json().then(j => {
    if (j.edges.some(e => e.lag && Math.abs(e.coef) >= 1)) j.warnings = ["动态线性部分不平稳：伴随矩阵谱半径 1.200 ≥ 1，序列会发散"];
    return { ok: true, status: 200, json: () => Promise.resolve(j) };
  });
});
const tab = el("section", { class: "tab", id: "tab-causal" }); const cb = el("div", { id: "causalBox" }); tab.append(cb); document.body.append(tab);
const P = (type, target, x, y) => { const ev = new Event(type, { bubbles: true, clientX: x, clientY: y, pointerId: 1 }); target.dispatchEvent(ev); };
const svgOf = () => $("causalGraph").querySelector("svg");
const nodeEl = (n) => svgOf().querySelector(`[data-node=${n}]`);
const labels = () => svgOf().querySelectorAll(".clabel");
const labelOf = (k) => labels().find(g => g.getAttribute("data-edge") === k) || null;
const labText = (k) => labelOf(k) && labelOf(k).querySelector("text").textContent;
const clickLabel = (k) => P("pointerdown", labelOf(k).querySelector("rect"), 165, 70);
const inl = () => $("causalInline");
const coefIn = () => inl().querySelector("input.ci-coef");
const lagIn = () => inl().querySelector("input.ci-lag");
const graphPosts = () => posted.filter(p => p.url === "/api/causal/from_graph");
const lastEdges = () => graphPosts().slice(-1)[0].body.edges;
const inMode = () => $("causalAddEdge").classList.contains("on");
(async () => {
  await causalInit(); await tick();
  const out = {};
  $("causalAddVar").click(); await tick();
  $("causalAddVar").click(); await tick();
  // 建 x1 → x2（系数 0.5），仍在连边模式
  P("pointerdown", nodeEl("x1"), 90, 70); P("pointerup", svgOf(), 90, 70);
  P("pointerdown", nodeEl("x2"), 240, 70);
  await tick(); await tick();
  out.inModeAfterEdge = inMode();
  const lab = labelOf("x1>x2>0");
  out.labelText = labText("x1>x2>0");
  out.labelTitle = lab && lab.querySelector("title").textContent;
  const rs = lab.querySelectorAll("rect");
  out.hitArea = +rs[0].getAttribute("height") >= 24 && +rs[0].getAttribute("width") >= +rs[1].getAttribute("width") + 12;

  // 1. 连边模式下点标签 → 就地输入框出现、带当前值；不退出连边模式
  let n0 = graphPosts().length;
  clickLabel("x1>x2>0"); await tick();
  out.opened = !!inl() && coefIn().value === "0.5" && lagIn().value === "0";
  out.focused = document.activeElement === coefIn();
  out.stillMode = inMode() && !svgOf().querySelector(".cband");
  out.bigEditorHidden = $("causalEditor").classList.contains("hidden");
  // 2. 输入 0.8 回车 → 系数变为 0.8，标签更新
  coefIn().value = "0.8"; key("Enter", coefIn()); await tick(); await tick();
  out.saved = graphPosts().length === n0 + 1 && lastEdges().find(e => e.from === "x1" && e.to === "x2").coef === 0.8;
  out.closedAfterSave = !inl();
  out.labelUpdated = labText("x1>x2>0");
  out.saveHint = $("causalHint").textContent;
  out.modeAfterSave = inMode();

  // 3. Esc 取消：不提交、不退出连边模式
  n0 = graphPosts().length;
  clickLabel("x1>x2>0"); await tick();
  coefIn().value = "3"; key("Escape", coefIn()); await tick();
  out.escClosed = !inl() && graphPosts().length === n0 && labText("x1>x2>0") === "0.8" && inMode();

  // 4. 无效输入被拒绝（字母、空、0），输入框留着并标红
  clickLabel("x1>x2>0"); await tick();
  const bad = {};
  for (const v of ["", "0", "1e9", "abc"]) {
    coefIn().value = v; key("Enter", coefIn()); await tick();
    bad[v || "empty"] = !!inl() && coefIn().classList.contains("ci-bad") && $("causalHint").classList.contains("causal-hint-err");
  }
  out.bad = bad;
  out.badNoPost = graphPosts().length === n0;
  // 5. ↑↓ 每次 ±0.1（从当前值算起；无效时从原值算起）
  key("ArrowUp", coefIn()); out.upFromOrig = coefIn().value;
  key("ArrowUp", coefIn()); out.up2 = coefIn().value;
  key("ArrowDown", coefIn()); key("ArrowDown", coefIn()); key("ArrowDown", coefIn()); out.down3 = coefIn().value;
  key("Escape", coefIn()); await tick();
  out.arrowNoPost = graphPosts().length === n0;

  // 6. 已选了起点（箭头拉着）时点标签：标签优先，箭头放下，打开就地编辑
  P("pointerdown", nodeEl("x1"), 90, 70); P("pointerup", svgOf(), 90, 70);
  out.bandBefore = !!svgOf().querySelector(".cband");
  clickLabel("x1>x2>0"); await tick();
  out.labelBeatsBand = !!inl() && !svgOf().querySelector(".cband") && inMode() && graphPosts().length === n0;
  key("Escape", coefIn()); await tick();

  // 7. 双击也能打开（第二下不重建输入框）
  P("dblclick", labelOf("x1>x2>0").querySelector("text"), 165, 70); await tick();
  const first = inl();
  out.dbl = !!first;
  clickLabel("x1>x2>0"); P("dblclick", labelOf("x1>x2>0"), 165, 70); await tick();
  out.dblSame = inl() === first && document.activeElement === coefIn();

  // 8. 失焦保存
  coefIn().value = "-0.3";
  document.activeElement = document.body;
  inl().querySelector("input").dispatchEvent(new Event("focusout", { bubbles: true, relatedTarget: null }));
  await tick(); await tick();
  out.blurSaved = !inl() && lastEdges().find(e => e.from === "x1").coef === -0.3 && labText("x1>x2>0") === "−0.3";
  // 焦点从系数框移到滞后框：不保存
  n0 = graphPosts().length;
  clickLabel("x1>x2>0"); await tick();
  document.activeElement = lagIn();
  coefIn().dispatchEvent(new Event("focusout", { bubbles: true, relatedTarget: lagIn() }));
  await tick();
  out.innerFocusKeeps = !!inl() && graphPosts().length === n0;

  // 9. 改滞后 + 平稳性警告
  coefIn().value = "1.2"; lagIn().value = "1"; key("Enter", lagIn()); await tick(); await tick();
  const e9 = lastEdges().find(e => e.from === "x1" && e.to === "x2");
  out.lagSaved = !!e9 && e9.lag === 1 && e9.coef === 1.2;
  out.lagLabel = labText("x1>x2>1");
  out.stabilityHint = $("causalHint").textContent.includes("不平稳") && $("causalHint").classList.contains("causal-hint-err");

  // 10. 退出连边模式后点标签同样可以改；删除这条边
  key("Escape");
  out.modeOff = !inMode();
  n0 = graphPosts().length;
  clickLabel("x1>x2>1"); await tick();
  out.openOutsideMode = !!inl() && coefIn().value === "1.2";
  inl().querySelector("button").click(); await tick(); await tick();
  out.deleted = graphPosts().length === n0 + 1 && lastEdges().length === 0 && !inl() && labels().length === 0;

  // 11. 原有行为：连边模式里点了起点，再点同一个变量 → 取消这次连边（不建边）
  $("causalAddEdge").click();
  $("causalEdgeLag").value = "0";
  n0 = graphPosts().length;
  P("pointerdown", nodeEl("x1"), 90, 70); P("pointerup", svgOf(), 90, 70);
  out.bandSel = !!svgOf().querySelector(".cband");
  P("pointerdown", nodeEl("x1"), 90, 70); P("pointerup", svgOf(), 90, 70);
  await tick();
  out.reclickCancels = !svgOf().querySelector(".cband") && graphPosts().length === n0
    && !nodeEl("x1").querySelector("circle").getAttribute("stroke-dasharray").includes("4");
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class CausalInlineNodeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = run_node(SCENARIO)

    def test_label_clickable(self):
        r = self.r
        self.assertTrue(r["inModeAfterEdge"], r)
        self.assertEqual(r["labelText"], "0.5")
        self.assertEqual(r["labelTitle"], "点击修改系数")
        self.assertTrue(r["hitArea"], "标签的点击范围应比文字底框大")

    def test_click_opens_with_value_in_edge_mode(self):
        r = self.r
        self.assertTrue(r["opened"] and r["focused"], r)
        self.assertTrue(r["stillMode"] and r["bigEditorHidden"], r)

    def test_enter_saves_and_updates_label(self):
        r = self.r
        self.assertTrue(r["saved"] and r["closedAfterSave"], r)
        self.assertEqual(r["labelUpdated"], "0.8")
        self.assertIn("已把 x1 → x2 的系数改为 0.8", r["saveHint"])
        self.assertTrue(r["modeAfterSave"])

    def test_escape_cancels(self):
        self.assertTrue(self.r["escClosed"], self.r)

    def test_invalid_rejected(self):
        r = self.r
        self.assertEqual(r["bad"], {"abc": True, "empty": True, "0": True, "1e9": True})
        self.assertTrue(r["badNoPost"])

    def test_arrow_keys_step(self):
        r = self.r
        self.assertEqual(r["upFromOrig"], "0.9")      # 输入无效时从原值 0.8 算起
        self.assertEqual(r["up2"], "1")
        self.assertEqual(r["down3"], "0.7")
        self.assertTrue(r["arrowNoPost"])

    def test_label_beats_band(self):
        self.assertTrue(self.r["bandBefore"] and self.r["labelBeatsBand"], self.r)

    def test_double_click(self):
        self.assertTrue(self.r["dbl"] and self.r["dblSame"], self.r)

    def test_blur_saves(self):
        self.assertTrue(self.r["blurSaved"], self.r)
        self.assertTrue(self.r["innerFocusKeeps"], self.r)

    def test_lag_and_stability(self):
        r = self.r
        self.assertTrue(r["lagSaved"], r)
        self.assertEqual(r["lagLabel"], "1.2 (t−1)")
        self.assertTrue(r["stabilityHint"], r)

    def test_outside_mode_and_delete(self):
        r = self.r
        self.assertTrue(r["modeOff"] and r["openOutsideMode"] and r["deleted"], r)

    def test_reclick_same_variable_cancels(self):
        self.assertTrue(self.r["bandSel"] and self.r["reclickCancels"], self.r)


if __name__ == "__main__":
    unittest.main()
