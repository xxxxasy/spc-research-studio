"""因果数据设计：方程 ↔ 因果图双向同步时不丢信息（论文 3.5 节“两种形式互为逆运算”）。

以前的错误：同一父变量既有线性项又有非线性项（c = 0.8*b + 0.3*b**2 + …）时，在图上改任意一条别的边后由图重写方程，
线性项 0.8*b 会丢。这里像用户一样：手写方程 → 解析并画图 → 在图上把 a → b 的系数从 0.5 改成 0.7 →
看方程文本里 c 的线性项、非线性项、常数项、噪声系数和噪声分布都还在；再生成 3000 行数据，导出 CSV 后用最小二乘独立核对
c 对 b、b² 的系数 ≈ 0.8、0.3。
"""
from __future__ import annotations

import re

import numpy as np
from playwright.sync_api import expect

from g1_support import export_dataset_csv, read_csv_text, wait_text
from test_g1_causal import _go

TEXT = "a = 1.5 + e1\nb = 0.5*a + e2\nc = 0.8*b + 0.3*b**2 - 0.5*e3\nc ~ t(0.4, df=4)"


def _msg(ui, pat, t=20):
    return wait_text(ui.page.locator("#causalMsg"), pat, t)


def test_graph_edit_keeps_linear_and_nonlinear_terms(ui):
    page = ui.page
    _go(ui)
    ta = page.locator("#causalText")
    ta.fill(TEXT)
    page.locator("#causalParse").click()
    m = _msg(ui, "已解析")
    page.wait_for_timeout(600)
    ui.check("3 个变量" in m, f"解析结果应是 3 个变量：{m}")
    # 线性加非线性的边：图上标“0.8 + 非线性”
    lab = page.locator("#causalGraph g.clabel[data-edge='b>c>0']")
    lab_txt = (lab.text_content() or "") if lab.count() else ""   # SVG 的 g 元素没有 inner_text
    ui.check("0.8" in lab_txt and "非线性" in lab_txt, f"b → c 边上应标“0.8 + 非线性”，实际“{lab_txt}”")
    # 在图上改另一条边 a → b：0.5 → 0.7
    page.locator("#causalGraph g.clabel[data-edge='a>b>0']").dispatch_event("pointerdown")
    page.wait_for_timeout(300)
    ci = page.locator("#causalInline input.ci-coef")
    expect(ci).to_be_visible()
    ci.fill("0.7")
    ci.press("Enter")
    _msg(ui, "已按图更新方程")
    page.wait_for_timeout(800)
    txt = ta.input_value()
    ui.shot("图上改边后的方程")
    c_line = next((ln for ln in txt.splitlines() if re.match(r"^c\s*=", ln)), "")
    ui.check(bool(re.search(r"^b\s*=\s*0\.7\s*\*\s*a\b", txt, re.M)), f"a → b 应改成 0.7：{txt!r}")
    ui.check(bool(re.search(r"0\.8\s*\*\s*b\b", c_line)), f"c 的线性项 0.8*b 应还在：{c_line!r}")
    ui.check(bool(re.search(r"0\.3\s*\*\s*b\s*\*\*\s*2", c_line)), f"c 的非线性项 0.3*b**2 应还在：{c_line!r}")
    ui.check(bool(re.search(r"-\s*0\.5\s*\*\s*e", c_line)), f"c 的噪声系数 −0.5 应还在：{c_line!r}")
    ui.check(bool(re.search(r"^a\s*=\s*1\.5\b", txt, re.M)), f"a 的常数项 1.5 应还在：{txt!r}")
    ui.check(bool(re.search(r"^c\s*~\s*t\(\s*0\.4\s*,\s*df\s*=\s*4", txt, re.M)), f"c 的噪声分布 t(0.4, df=4) 应还在：{txt!r}")
    # 生成数据，独立核对系数
    page.locator("#causalN").fill("3000")
    page.locator("#causalSeed").fill("3")
    name = "E2E-g1-往返"
    page.locator("#causalName").fill(name)
    page.locator("#causalSave").click()
    m = _msg(ui, r"已存为|须|请|不|错", 40)
    ui.check("已存为" in m, f"生成数据集：{m}")
    if "已存为" not in m:
        return
    rows = read_csv_text(export_dataset_csv(ui, name, name))
    a = np.array([float(r["a"]) for r in rows])
    b = np.array([float(r["b"]) for r in rows])
    c = np.array([float(r["c"]) for r in rows])
    X = np.column_stack([np.ones(len(b)), b, b ** 2])
    k, *_ = np.linalg.lstsq(X, c, rcond=None)
    kb, *_ = np.linalg.lstsq(np.column_stack([np.ones(len(a)), a]), b, rcond=None)
    ui.note(f"c ~ 1 + b + b²：{k.round(3).tolist()}；b ~ 1 + a：{kb.round(3).tolist()}；a 均值 {a.mean():.3f}")
    ui.check(abs(k[1] - 0.8) < 0.05 and abs(k[2] - 0.3) < 0.03, f"c 对 b、b² 的回归系数应≈0.8、0.3：{k.round(3).tolist()}")
    ui.check(abs(kb[1] - 0.7) < 0.05, f"b 对 a 的回归系数应≈0.7（图上改过）：{kb.round(3).tolist()}")
    ui.check(abs(a.mean() - 1.5) < 0.1, f"a 的均值应≈1.5（常数项）：{a.mean():.3f}")
