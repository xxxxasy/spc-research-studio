"""g2 · 质量控制图页：每个数字 / 文字输入框都试一遍非常规输入（空、0、负数、小数、远超范围、填不成数字的字符、特殊字符、超长文字）。

每次都先有一张正常的旧图，再填坏值点“画控制图”，看：
- 是否报错（该报错的必须报错，不能悄悄改成别的值或当成没填）；
- 报错是不是中文、说人话（不露英文参数名、异常类名）；
- 红字是否贴在这个框旁（aria-invalid + 框后的提示）；
- 旧图是否标“这是上一次输入的结果（这次输入有误，没有重算）”，而不是像新结果一样显示；
- 改完框、还没点按钮时，旧图是否先标“旧结果：参数已改，尚未重算”。
该算的值（合法的边界值）要算出来，且结果里写的参数和填的一致。
"""
from __future__ import annotations

import re

import pytest

from conftest import OUT
from g2_data import attr_data, var_data
from g2util import (HAN, INTERNAL, auto_off, field_error, figures, go, import_csv, kv_table, msg_state, pick, pick_ds, rows,  # noqa: F401
                    setv, show, stale_note)
from test_g2_cc_charts import choose, run_cc

DATA_DIR = OUT / "inputs" / "g2"
STALE = "旧结果"
FAILED = "这是上一次输入的结果"

LONG = "1, " * 3400   # 约 1 万字


def probe(ui, rows, t, row, fid, label, setup, cases, check_ok=None):
    """setup()：选好图、数据和其它参数（都是合法值）；cases：[(填的值, 'err' | 'ok' | 'any')]。"""
    setup()
    err, m = run_cc(t)
    if err:
        rows.rec(row, f"{label}：先用合法值画一张图", "画出图", f"报错：{m}", False, ui.shot(f"{fid}-基线报错"))
        return
    box = t.locator(f"#{fid}")
    for v, want in cases:
        shown_v = v if len(str(v)) < 40 else f"{str(v)[:20]}…（{len(str(v))} 字）"
        setup()
        err0, _ = run_cc(t)          # 每次都从一张新画好的图开始
        setv(box, v)
        pre = stale_note(t)
        err, m = run_cc(t)
        fe = field_error(box)
        note = stale_note(t)
        figs = figures(t.locator("#ccOut"))
        bad = []
        if want == "err":
            if not err:
                est = kv_table(t.locator("#ccOut"))
                bad.append(f"没有报错，照样画了图（输入被悄悄当成了别的值？）估计值表：{dict(list(est.items())[:6])}")
            else:
                if ui.lang == "zh" and not HAN.search(m):
                    bad.append(f"报错不是中文：{m}")
                if ui.lang == "zh" and INTERNAL.search(m):
                    bad.append(f"报错里露出程序内部写法：{m}")
                if "INVALID" not in fe and not fe:
                    bad.append("红字没有贴到这个输入框旁（框没有标出错）")
                if figs and FAILED not in note:
                    bad.append(f"旧图没有标“这是上一次输入的结果”，提示条：“{note}”")
        elif want == "ok":
            if err:
                bad.append(f"合法值却报错：{m}")
            elif check_ok:
                bad += check_ok(v)
        if STALE not in pre and not (want == "err" and not str(v).strip()) and str(v) != "":
            # 改了框、还没点按钮：旧图应先标“旧结果”（框里原来就是这个值时不会变，不算）
            if pre == "" and figs:
                bad.append("改完输入框、还没点按钮时，旧图没有标“旧结果：参数已改，尚未重算”")
        got = (f"报错“{m}”；框旁：{fe or '（无）'}；提示条：{note or '（无）'}" if err else f"画出了图（{len(figs)} 张）；提示条：{note or '（无）'}")
        rows.rec(row, f"{label}：填“{shown_v}”后点“画控制图”", "报中文错、贴在框旁、旧图标“上一次输入的结果”" if want == "err" else "正常算出、参数和填的一致" if want == "ok" else "报错或算出都可以，但不能露程序写法",
                 got + ("；" + "；".join(bad) if bad else ""), not bad,
                 ui.shot(f"{fid}-{re.sub(r'[^0-9A-Za-z.-]+', '_', str(v))[:12] or 'empty'}") if bad else "")


def test_cc_bad_inputs(ui, rows):
    """质量控制图页每个输入框的非常规输入：报错说人话、贴在框旁、旧图标旧，合法边界值能算"""
    rows.allow_400 = True   # 这个用例里故意填错
    V = var_data(DATA_DIR / "inp", 2024122461)
    A = attr_data(DATA_DIR / "inp", 2024122462)
    nv, na = "G2-输入-计量", "G2-输入-计数"
    import_csv(ui, V["path"], nv)
    import_csv(ui, A["path"], na)
    t = go(ui, "质量控制图")
    auto_off(t)

    # 上一个框的测试会留下设置（给定参数、只画几行、剔除…）：每次先把这些共用的框恢复成页面默认值
    DEFAULTS = {"ccLimSrc": "estimate", "ccRowFrom": "", "ccRowTo": "", "ccPhase1": "", "ccExclude": "", "ccAutoRounds": "0",
                "ccTransform": "none", "ccRules": "we"}

    def reset_common(skip):
        t.page.evaluate("""([s, d]) => { for (const [k, v] of Object.entries(d)) { if (s.includes(k)) continue;
            const e = document.getElementById(k); if (!e || e.value === v) continue;
            e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); } }""",
                   [list(skip), DEFAULTS])

    def base(chart, ds=nv, col="直径", **extra):
        def f():
            reset_common(extra.keys())
            pick_ds(t.locator("#ccDs"), ds)
            choose(t, chart)
            pick(t.locator("#ccCol"), col)
            for k, v in extra.items():
                el = t.locator(f"#{k}")
                if (el.evaluate("e => e.tagName") or "").upper() == "SELECT":
                    pick(el, v)
                else:
                    setv(el, v)
        return f

    def lam_shown(v):
        e = kv_table(t.locator("#ccOut"))
        return [] if str(v) in e.get("λ / L", "") else [f"填 λ = {v}，结果“λ / L”显示 {e.get('λ / L')}"]

    probe(ui, rows, t, "F0505", "ccSize", "X̄-R 子组大小", base("xbar_r", ccSubMode="size", ccSize=5),
          [("", "err"), ("0", "err"), ("1", "err"), ("-2", "err"), ("2.5", "err"), ("1e9", "err"), ("1e", "err"), ("4", "ok")])
    probe(ui, rows, t, "F0513", "ccLam", "EWMA 平滑系数 λ", base("ewma", ccLam=0.2, ccLw=3),
          [("", "err"), ("0", "err"), ("-0.2", "err"), ("1.5", "err"), ("1e9", "err"), ("1e", "err"), ("1", "ok")], lam_shown)
    probe(ui, rows, t, "F0514", "ccLw", "EWMA 控制限宽度 L", base("ewma", ccLam=0.2, ccLw=3),
          [("", "err"), ("0", "err"), ("-1", "err"), ("7", "err"), ("1e", "err"), ("2.5", "ok")])
    probe(ui, rows, t, "F0515", "ccK", "CUSUM 参考值 k", base("cusum", ccK=0.5, ccH=4, ccFir=0),
          [("", "err"), ("-1", "err"), ("4", "err"), ("1e", "err"), ("0", "ok")])
    probe(ui, rows, t, "F0516", "ccH", "CUSUM 决策区间 h", base("cusum", ccK=0.5, ccH=4, ccFir=0),
          [("", "err"), ("0", "err"), ("-1", "err"), ("1e9", "err"), ("1e", "err"), ("5", "ok")])
    probe(ui, rows, t, "F0517", "ccFir", "CUSUM 快速初始响应 FIR", base("cusum", ccK=0.5, ccH=4, ccFir=0),
          [("", "err"), ("-0.5", "err"), ("2", "err"), ("1e", "err"), ("1", "ok")])
    probe(ui, rows, t, "F0518", "ccSpan", "MA 跨度 w", base("ma", ccSpan=3),
          [("", "err"), ("1", "err"), ("2.5", "err"), ("1e9", "err"), ("1e", "err"), ("2", "ok")])
    probe(ui, rows, t, ["F0522", "H099"], "ccTheta0", "非参数图 目标中位数 θ₀", base("np_sign", ccSubMode="column", ccBy="批次", ccAlpha=0.0027),
          [("", "ok"), ("1e", "err"), ("10", "ok")])
    probe(ui, rows, t, ["F0523", "H116"], "ccAlpha", "非参数图 名义误报率 α", base("np_wilcoxon", ccSubMode="column", ccBy="批次", ccAlpha=0.0027),
          [("", "err"), ("0", "err"), ("-0.01", "err"), ("0.5", "err"), ("1e", "err"), ("0.05", "ok"), ("0.000001", "ok")])
    probe(ui, rows, t, "F0525", "ccLambda", "Box-Cox 的 λ", base("imr", ccTransform="boxcox"),
          [("", "ok"), ("9", "err"), ("-9", "err"), ("1e", "err"), ("0.5", "ok")])
    probe(ui, rows, t, "F0534", "ccPhase1", "用前几个点估计控制限", base("imr", ccPhase1=""),
          [("1", "err"), ("0", "err"), ("-5", "err"), ("2.5", "err"), ("1e9", "err"), ("1e", "err"), ("50", "ok")])
    probe(ui, rows, t, "F0529", "ccRowFrom", "只画这几行：从第几行", base("imr", ccRowFrom="", ccRowTo=""),
          [("0", "err"), ("-1", "err"), ("2.5", "err"), ("1e9", "err"), ("1e", "err"), ("10", "ok")])
    probe(ui, rows, t, "F0530", "ccRowTo", "只画这几行：到第几行", base("imr", ccRowFrom="20", ccRowTo=""),
          [("0", "err"), ("5", "err"), ("2.5", "err"), ("1e", "err"), ("80", "ok")])
    probe(ui, rows, t, "F0536", "ccExclude", "剔除的点", base("imr", col="直径离群", ccExclude=""),
          [("abc", "err"), ("<script>alert(1)</script>", "err"), ("999", "err"), ("1-100", "err"), (LONG, "any"), ("   ", "ok"), ("3, 40", "ok")])
    rows.rec("F0536", "剔除的点里填 <script> 等特殊字符", "页面不执行脚本（没有弹窗）", f"弹窗：{ui.dialogs}", not ui.dialogs)
    probe(ui, rows, t, "F0537", "ccAutoRounds", "自动迭代剔除的轮数", base("imr", col="直径离群", ccExclude="", ccAutoRounds=0),
          [("-1", "err"), ("21", "err"), ("2.5", "err"), ("1e", "err")])
    probe(ui, rows, t, ["F0539", "F0533"], "ccMu", "给定参数：已知均值", base("imr", ccLimSrc="known", ccMu=10, ccSigma=0.05),
          [("1e", "err"), ("", "ok"), ("10", "ok")])
    probe(ui, rows, t, ["F0540", "F0533"], "ccSigma", "给定参数：已知标准差", base("imr", ccLimSrc="known", ccMu=10, ccSigma=0.05),
          [("0", "err"), ("-1", "err"), ("1e", "err"), ("0.05", "ok")])
    probe(ui, rows, t, ["F0511", "H083", "H088"], "ccN", "P 图 样本量（每次）", base("p", ds=na, col="不合格数", ccNMode="const", ccN=120),
          [("", "err"), ("0", "err"), ("-3", "err"), ("2.5", "err"), ("1e", "err"), ("10", "err"), ("150", "ok")])
    probe(ui, rows, t, "F0541", "ccP0", "P 图 已知的不合格品率", base("p", ds=na, col="不合格数", ccNMode="const", ccN=120, ccLimSrc="known", ccP0=0.08),
          [("0", "err"), ("1.5", "err"), ("-0.1", "err"), ("1e", "err"), ("0.08", "ok")])

    # 判异规则的参数（自选规则）：H116 非数字不能静默用默认值
    def rules_base():
        base("imr")()
        pick(t.locator("#ccRules"), "custom")
        d = t.locator("#ccRuleDetails")
        if not d.evaluate("e => e.open"):
            d.locator("summary").click()
    probe(ui, rows, t, ["F0531", "F0532", "H116"], "ccR1_k", "判异规则 1 的参数 k", rules_base, [("1e", "err"), ("0", "err"), ("-1", "err"), ("2.5", "ok")])
    probe(ui, rows, t, ["F0531", "H116"], "ccR2_n", "判异规则 2 的参数 n", rules_base, [("1e", "err"), ("0", "err"), ("2.5", "err"), ("7", "ok")])
    amin = t.locator("#ccAlpha").get_attribute("min")
    rows.rec("H116", "看“名义误报率 α”输入框的下限", "和后端一致：0.000001", amin, amin in ("0.000001", "1e-6"))
