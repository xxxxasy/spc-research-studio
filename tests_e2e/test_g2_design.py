"""g2 · 方法设计 › 神经网络结构 / 可解释性设计 / 优化设计。

神经网络：5 个模板逐个载入，3 个模板的参数个数按教科书公式自己算（全连接 in×out+out、LSTM 4·(u·(in+u)+u)、
一维卷积 f·k·c+f）；添加层 / 撤销 / 重做 / 任务 / 窗口 / 变量个数（含非法值）、点图上的层改参数（神经元个数、
输出整个序列、激活函数、卷积边界）、残差连接（从输入连 → 取消、删除连接、层里的“删除”）、模拟过程训练并校准
（ARL₀ 在目标的 max(3·SE, 10%) 内）、改结构后旧结果标旧、送到模拟页、复制控制图设置、导出 8 种、导入结构 JSON（含坏文件）、
用数据集训练（第一列是序号时默认不勾它）。
可解释性：统计量下拉、检查可分解性（T² 是二次型、max 不可直接相加）、数据集模式默认勾选的列、二次型分解和 MYT 分解在报警点
的各项与 numpy 按第一阶段均值 / 样本协方差算的 T²、MYT 条件项对照、两种可解释模型、本机统计量面板（没有插件时的提示）。
优化设计：EWMA、CUSUM 统计设计（各方法找到的设计，ARL₀ / ARL₁ 用自己写的马尔可夫链重算对照）、蒙特卡洛核对、
区间平均、X̄ 经济设计（费用、α、1−β 按 Lorenzen–Vance 公式自己算）、EWMA 经济设计、约束、搜索范围、非法输入、旧结果。
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from contextlib import contextmanager

import numpy as np
import pytest
from playwright.sync_api import expect

import g2_indep as IND
from conftest import OUT
from g2_data import _write, f6
from g2util import (HAN, INTERNAL, attr_leaks, export_svg, field_error, figures, go, import_csv, msg_state, object_leaks, pick,  # noqa: F401
                    rows, setv, show, text_leaks, wait_idle)

DATA_DIR = OUT / "inputs" / "g2"
DL = OUT / "downloads"


@contextmanager
def part(ui, rows, ids, what):
    """一段操作：脚本出错时记“没测（脚本中途出错）”并截图，后面的段照样做。"""
    try:
        yield
    except Exception as e:   # noqa: BLE001
        rows.rec(ids, what, "—", f"没测：这一段脚本中途出错：{str(e)[:400]}", None, ui.shot("脚本出错-" + what[:20]))


def rs_head(page, key):
    loc = page.locator(f".rsbar[data-rs='{key}'] .rs-ctx")
    return loc.first.inner_text().strip() if loc.count() and loc.first.is_visible() else ""


def rs_note(page, key):
    loc = page.locator(f".rsbar[data-rs='{key}'] .rsnote")
    return loc.first.inner_text().strip() if loc.count() and loc.first.is_visible() else ""


def table_rows(scope, first_head=None):
    return scope.evaluate("""(o, h) => { const out = [];
        for (const t of o.querySelectorAll('table')) { const hd = t.rows[0] ? [...t.rows[0].cells].map(c => c.textContent.trim()) : [];
          if (h && hd[0] !== h) continue;
          out.push([hd, ...[...t.rows].slice(1).map(r => [...r.cells].map(c => c.textContent.trim()))]); }
        return out; }""", first_head)


def num(s):
    m = re.search(r"[-−]?\d[\d,]*\.?\d*(?:[eE][-+]?\d+)?", str(s))
    return float(m.group(0).replace(",", "").replace("−", "-")) if m else float("nan")


def save_dl(ui, click, tag, timeout=30000):
    try:
        with ui.page.expect_download(timeout=timeout) as d:
            click()
        dl = d.value
        DL.mkdir(parents=True, exist_ok=True)
        dst = DL / f"{ui.name}-{tag}-{dl.suggested_filename}"
        dl.save_as(str(dst))
        return dst
    except Exception:   # noqa: BLE001
        return None


# ============================================================================ 神经网络结构
def nn_label(t, text):
    return t.locator("label").filter(has=t.page.locator("span", has_text=re.compile("^" + re.escape(text) + "$"))).locator("input, select").first


def nn_params(t):
    m = re.search(r"参数个数：\s*([\d,]+)", t.locator("#nnSum").inner_text())
    return int(m.group(1).replace(",", "")) if m else None


def nn_layer_rows(t):
    tb = table_rows(t.locator("#nnLayerTable"))
    return tb[0][1:] if tb else []


def nn_click_block(t, bid):
    b = t.locator(f"#nnDiag [data-id='{bid}']").first
    b.dispatch_event("click")
    t.page.wait_for_timeout(400)


def nn_load(t, key):
    t.locator("#nnTpl").select_option(value=key)
    t.get_by_role("button", name="载入模板", exact=True).click()
    t.page.wait_for_function("() => /参数个数/.test((document.getElementById('nnSum') || {}).textContent || '')", timeout=20000)
    t.page.wait_for_timeout(800)


def test_nn_structure_editor(ui, rows):
    """神经网络结构页：模板、参数个数（自己算）、增删层、撤销重做、任务、窗口和变量个数的非法值、改层参数、残差连接"""
    rows.allow_400 = True
    t = go(ui, "神经网络结构")
    expect(t.locator("#nnTpl")).to_be_visible(timeout=20000)
    opts = t.locator("#nnTpl").evaluate("s => [...s.options].map(o => [o.value, o.textContent.trim()])")
    rows.rec("F0388", "看“模板”下拉框", "有 5 个模板（MLP-AE、ResNet-AE、1D-CNN-AE、LSTM 一步预测、CNN-LSTM），选项文字看得到",
             opts, len(opts) >= 5 and all(o[1] for o in opts))
    with part(ui, rows, ["F0389", "F0393", "H065"], "逐个载入模板"):
        for key, _ in opts:
            nn_load(t, key)
            got = nn_params(t)
            shown = t.locator("#nnTpl").evaluate("s => s.options[s.selectedIndex] ? s.options[s.selectedIndex].textContent.trim() : ''")
            errs = [e.inner_text() for e in t.locator("#nnErrs").get_by_text(re.compile("^✗")).all()]
            if key in ("mlp_ae", "lstm_pred", "cnn_ae"):
                want = IND.nn_params_template(key)
                rows.rec(["F0389", "F0393"], f"选模板 {key}、点“载入模板”，看结构摘要的参数个数", f"{want}（按各层公式自己算）",
                         f"{got}；结构报错 {errs or '无'}", got == want and not errs, ui.shot(f"模板-{key}"))
            else:
                rows.rec(["F0389", "F0393"], f"选模板 {key}、点“载入模板”", "结构摘要有参数个数、没有结构报错", f"参数 {got}；报错 {errs or '无'}",
                         got is not None and got > 0 and not errs)
            rows.rec("H065", f"模板 {key} 选好后看下拉框", "下拉框里显示模板名字（不是只剩一个箭头）", f"显示“{shown}”", bool(shown))
    with part(ui, rows, ["F0390", "F0391", "F0392"], "添加层、撤销、重做"):
        nn_load(t, "mlp_ae")
        n0, p0 = len(nn_layer_rows(t)), nn_params(t)
        t.get_by_role("button", name="添加层", exact=True).click()
        t.page.wait_for_timeout(1200)
        n1, p1 = len(nn_layer_rows(t)), nn_params(t)
        rows.rec("F0390", "选默认层类型、点“添加层”", "“每层在做什么”表多一行、参数个数变", f"行数 {n0} → {n1}；参数 {p0} → {p1}", n1 == n0 + 1)
        t.locator("#nnUndoBtn").click()
        t.page.wait_for_timeout(1200)
        n2, p2 = len(nn_layer_rows(t)), nn_params(t)
        rows.rec("F0391", "点“撤销”", "回到添加前（行数、参数个数都还原）", f"行数 {n2}；参数 {p2}", n2 == n0 and p2 == p0)
        t.locator("#nnRedoBtn").click()
        t.page.wait_for_timeout(1200)
        n3, p3 = len(nn_layer_rows(t)), nn_params(t)
        rows.rec("F0392", "点“重做”", "又加回那一层", f"行数 {n3}；参数 {p3}", n3 == n1 and p3 == p1)
    with part(ui, rows, ["F0394"], "任务切换"):
        nn_load(t, "mlp_ae")
        task = t.locator("#nnTask")
        task.select_option(value="predictor")
        t.page.wait_for_timeout(1500)
        pr = nn_params(t)
        want = IND.dense_params(8, 16) + IND.dense_params(16, 4) + IND.dense_params(4, 16) + IND.dense_params(16, 1)
        rows.rec("F0394", "MLP-AE 把“任务”改成“一步预测”", f"输出层变成 16→1，参数个数 = {want}", f"{pr}", pr == want)
        task.select_option(value="autoencoder")
        t.page.wait_for_timeout(1200)
    with part(ui, rows, ["F0395", "F0396", "H068"], "窗口和变量个数的非法值"):
        nn_load(t, "mlp_ae")
        for fid, label, bad_vals, good, want_fn in (
                ("nnWin", "时间窗口", ["0", "100", "2.5", "", "-3"], "12", lambda: IND.dense_params(12, 16) + 16 * 4 + 4 + 4 * 16 + 16 + IND.dense_params(16, 12)),
                ("nnP", "变量个数", ["0", "21", "1.5", ""], "2", lambda: IND.dense_params(16, 16) + 68 + 80 + IND.dense_params(16, 16))):
            box = t.locator(f"#{fid}")
            for v in bad_vals:
                before = nn_params(t)
                setv(box, v)
                t.page.wait_for_timeout(800)
                fe = field_error(box)
                after = nn_params(t)
                rows.rec(["F0395" if fid == "nnWin" else "F0396", "H068"], f"{label}填“{v}”", "框旁报“须为 … 之间的整数”、结构不变（不悄悄改成边界值）",
                         f"框旁：{fe or '（无）'}；参数 {before} → {after}", bool(fe) and HAN.search(fe) is not None and after == before)
            setv(box, good)
            t.page.wait_for_timeout(1200)
            got, want = nn_params(t), want_fn()
            rows.rec(["F0395" if fid == "nnWin" else "F0396"], f"{label}填合法值 {good}", f"参数个数 = {want}（自己算），红字消失",
                     f"{got}；框旁：{field_error(box) or '（无）'}", got == want and not field_error(box))
            setv(box, "8" if fid == "nnWin" else "1")
            t.page.wait_for_timeout(1000)
    with part(ui, rows, ["F0425"], "改激活函数"):
        nn_load(t, "mlp_ae")
        nn_click_block(t, "L3")
        fn = t.locator("#nnInsp select").first
        fn.select_option(value="relu")
        t.page.wait_for_timeout(1000)
        lr = [r for r in nn_layer_rows(t) if r and r[0] == "L3"]
        rows.rec("F0425", "点图上的激活层 L3，“函数”改成 relu", "“每层在做什么”里 L3 写 relu", lr, bool(lr) and "relu" in " ".join(lr[0]).lower(),
                 ui.shot("改激活函数"))
    with part(ui, rows, ["F0393"], "改神经元个数"):
        nn_load(t, "mlp_ae")
        nn_click_block(t, "L4")
        u = t.locator("#nnInsp input[type=number]").first
        setv(u, 3)
        t.page.wait_for_timeout(1200)
        want = IND.dense_params(8, 16) + IND.dense_params(16, 3) + IND.dense_params(3, 16) + IND.dense_params(16, 8)
        rows.rec("F0393", "点图上的 L4（16→4 的全连接），神经元个数改成 3", f"参数个数 = {want}（自己算）", nn_params(t), nn_params(t) == want)
    with part(ui, rows, ["F0424"], "LSTM 输出整个序列"):
        nn_load(t, "lstm_pred")
        nn_click_block(t, "L1")
        cb = t.locator("#nnInsp input[type=checkbox]").first
        cb.check()
        t.page.wait_for_timeout(1500)
        lr = [r for r in nn_layer_rows(t) if r and r[0] == "L1"]
        rows.rec("F0424", "LSTM 模板点 L1，勾“输出整个序列”", "L1 的输出形状变成 (10, 16)（每个时刻都输出）", lr, bool(lr) and "(10, 16)" in " ".join(lr[0]))
    with part(ui, rows, ["F0426"], "卷积边界"):
        nn_load(t, "cnn_ae")
        nn_click_block(t, "L1")
        sel = t.locator("#nnInsp select").first
        sel.select_option(value="valid")
        t.page.wait_for_timeout(1500)
        lr = [r for r in nn_layer_rows(t) if r and r[0] == "L1"]
        rows.rec("F0426", "1D-CNN-AE 点 L1，“边界”改成 valid", "L1 输出长度 12 − 3 + 1 = 10：输出形状 (10, 8)", lr, bool(lr) and "(10, 8)" in " ".join(lr[0]))
    with part(ui, rows, ["F0423", "F0421"], "从输入连残差、取消"):
        nn_load(t, "mlp_ae")
        nn_click_block(t, "input")
        b = t.locator("#nnInsp").get_by_role("button", name="从输入连残差…")
        has = b.count() > 0
        if has:
            b.click()
            t.page.wait_for_timeout(500)
        txt = t.locator("#nnInsp").inner_text()
        rows.rec("F0423", "点图上的“输入”、点“从输入连残差…”", "提示“起点：input。现在点后面要加到的那一层”", txt[:160], has and "起点" in txt)
        c = t.locator("#nnInsp").get_by_role("button", name="取消", exact=True)
        if c.count():
            c.click()
            t.page.wait_for_timeout(500)
        rows.rec("F0421", "再点“取消”", "回到提示“点上面结构图里的一层…”，没有加连接", t.locator("#nnInsp").inner_text()[:120],
                 "起点" not in t.locator("#nnInsp").inner_text())
    with part(ui, rows, ["F0422", "F0427"], "删除残差连接"):
        nn_load(t, "res_ae")
        def nres():
            return sum(1 for r in nn_layer_rows(t) if "残差" in " ".join(r))
        r0 = nres()
        arc = t.locator("#nnDiag [data-res='0']").first
        arc.dispatch_event("click")
        t.page.wait_for_timeout(500)
        d = t.locator("#nnInsp").get_by_role("button", name="删除这条连接")
        if d.count():
            d.click()
            t.page.wait_for_timeout(1200)
        r1 = nres()
        rows.rec("F0422", "ResNet-AE 点图上的第一条残差弧、点“删除这条连接”", "少一条残差连接", f"带残差的层 {r0} → {r1}", d.count() >= 0 and r1 == r0 - 1)
        nn_load(t, "res_ae")
        nn_click_block(t, "L11")
        dd = t.locator("#nnInsp li").get_by_role("button", name="删除", exact=True)
        has = dd.count() > 0
        if has:
            dd.first.click()
            t.page.wait_for_timeout(1200)
        rows.rec("F0427", "点 L11，在“残差连接 L11 → L12”旁点“删除”", "少一条残差连接", f"有删除按钮={has}；带残差的层 {r0} → {nres()}", has and nres() == r0 - 1)
    with part(ui, rows, ["H069"], "760 宽时每层表"):
        nn_load(t, "res_ae")
        ui.page.set_viewport_size({"width": 760, "height": 900})
        ui.page.wait_for_timeout(800)
        sw = ui.page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
        tbw = t.locator("#nnLayerTable").evaluate("e => [e.scrollWidth, e.getBoundingClientRect().width]")
        rows.rec("H069", "窗口宽 760 像素，看“每层在做什么”表", "页面不被撑宽（document 宽 ≤ 窗口宽），表在自己的滚动框里",
                 f"页面宽 {sw[0]} / 窗口 {sw[1]}；表 {tbw}", sw[0] <= sw[1] + 2, ui.shot("760-每层表", full_page=True))
        ui.page.set_viewport_size({"width": 1440, "height": 900})
    leaks = object_leaks(t)
    rows.rec("F0388", "整页查“[object …]”“undefined”“NaN”", "没有", leaks or "没有", not leaks)
    rows.skip("H064", "结构图好不好看", "纯外观，界面线程在重做；截图已存（模板-*.png）供用户看")


def nn_set(t, **kv):
    for k, v in kv.items():
        el = t.locator(f"#{k}")
        show(el)
        if (el.evaluate("e => e.tagName") or "").upper() == "SELECT":
            el.select_option(value=str(v))
        else:
            setv(el, v)


def nn_train(t, timeout=400):
    b = t.locator("#nnTrainBtn")
    expect(b).to_be_enabled(timeout=20000)
    b.click()
    wait_idle(b, timeout)
    return msg_state(t.locator("#nnTrainMsg"))


def nn_result(t):
    tb = table_rows(t.locator("#nnResult"), "项目")
    return {r[0]: r[1] for r in tb[0][1:]} if tb else {}


def test_nn_train_export(ui, rows):
    """神经网络：模拟过程训练并校准（ARL₀ 核对）、非法训练参数、改结构标旧、送到模拟页、复制设置、导出 8 种、导入 JSON"""
    rows.allow_400 = True
    ui.ctx.grant_permissions(["clipboard-read", "clipboard-write"])
    t = go(ui, "神经网络结构")
    expect(t.locator("#nnTpl")).to_be_visible(timeout=20000)
    nn_load(t, "mlp_ae")
    fields = dict(nnSource="simulate", nnModel="iid", nnPhi="0", nnCorr="0.5", nnNTrain="400", nnFault="mean_shift", nnDelta="2",
                  nnTau="101", nnLen="300", nnEpochs="20", nnLr="0.003", nnBatch="64", nnPatience="5", nnWd="0.0001", nnSmooth="1",
                  nnTarget="370", nnSeed="3", nnBudget="fast")
    with part(ui, rows, ["F0397", "F0398", "F0399", "F0400", "F0401", "F0402", "F0403", "F0404", "F0405", "F0410", "F0411", "F0412",
                         "F0413", "F0414", "F0415", "F0416", "F0417", "F0418", "F0419"], "模拟过程训练并校准"):
        nn_set(t, **fields)
        err, m = nn_train(t)
        R = nn_result(t)
        ui.shot("训练结果", full_page=True)
        a_txt = R.get("验证 ARL₀（± 标准误）", "")
        ok_arl = False
        if "±" in a_txt:
            a, se = num(a_txt), num(a_txt.split("±")[1])
            ok_arl = abs(a - 370) <= max(3 * se, 37)
        rows.rec(["F0419", "F0416", "F0418"], "iid、N=400、20 轮、目标 370、快速档，点“训练并校准”",
                 "出结果；目标 ARL₀ = 370；验证 ARL₀ 在 370 的 max(3·SE, 10%) 内", f"报错={err} {m}；目标 {R.get('目标 ARL₀')}；验证 {a_txt}",
                 not err and num(R.get("目标 ARL₀", "")) == 370 and ok_arl)
        rows.rec("F0419", "结果里的参数个数", f"{IND.nn_params_template('mlp_ae')}（和结构摘要一致）", R.get("参数个数"),
                 num(R.get("参数个数", "")) == IND.nn_params_template("mlp_ae"))
        ep = R.get("训练轮数（最好的一轮）", "")
        rows.rec(["F0410", "F0413"], "看“训练轮数（最好的一轮）”", "不超过填的 20 轮", ep, 0 < num(ep) <= 20)
        fa = R.get("首次报警（检测延迟）", "")
        rows.rec(["F0402", "F0403", "F0404", "F0405"], "看演示路径上的首次报警", "在 τ = 101 之后（均值偏移 2σ），延迟 = 首次报警 − τ + 1 或 − τ",
                 fa or "（没有报警）", bool(fa) and num(fa) >= 101)
        tm = num(R.get("训练集上统计量的均值", "nan"))
        rows.rec(["F0398", "F0399", "F0400", "F0401"], "看“训练集上统计量的均值”", "在控时约为 1（0.5–2）", tm, 0.5 < tm < 2.0)
        rows.rec("F0419", "结果里的图", "有损失曲线和监控图两张图", t.locator("#nnResult .figure svg").count(), t.locator("#nnResult .figure svg").count() >= 2)
        head = rs_head(ui.page, "nn")
        rows.rec(["H065"], "看结果上方“本结果：”", "写明结构（模板 / 层）和训练数据", head or "（没有）", bool(head) and ("MLP" in head or "层" in head or "自编码" in head))
    with part(ui, rows, ["F0429"], "复制控制图设置"):
        b = t.locator("#nnResult").get_by_role("button", name="复制控制图设置")
        b.click()
        t.page.wait_for_timeout(800)
        m = t.locator("#nnTrainMsg").inner_text()
        clip = ui.page.evaluate("() => navigator.clipboard.readText().catch(e => 'ERR ' + e)")
        ok = False
        try:
            ok = isinstance(json.loads(clip), dict)
        except Exception:   # noqa: BLE001
            pass
        rows.rec("F0429", "点“复制控制图设置”", "提示“已复制。”，剪贴板里是控制图设置 JSON", f"提示“{m}”；剪贴板前 120 字：{clip[:120]}", ok and "已复制" in m)
    with part(ui, rows, ["H066", "H065"], "改结构后标旧"):
        t.get_by_role("button", name="添加层", exact=True).click()
        t.page.wait_for_timeout(1500)
        hint = t.locator("#nnResult").inner_text()
        note = rs_note(ui.page, "nn")
        rows.rec("H066", "训练完后点“添加层”", "旧结果标“旧结果 / 结构改过”", f"提示条：{note or '（无）'}；结果区：{hint[:80]}",
                 bool(note) or "结构在训练后改过" in hint, ui.shot("改结构后"))
        t.locator("#nnUndoBtn").click()
        t.page.wait_for_timeout(1000)
    with part(ui, rows, ["F0420"], "导出与导入"):
        exp = t.locator(".panel, section, div").filter(has=ui.page.get_by_role("button", name="导入结构 JSON…")).last
        got = {}
        for lab, ext in (("draw.io", ".drawio"), ("PowerPoint", ".pptx"), ("SVG", ".svg"), ("PNG", ".png"), ("PDF", ".pdf"),
                         ("PyTorch 代码", ".py"), ("numpy 代码", ".py"), ("结构 JSON", ".json")):
            b = exp.get_by_role("button", name=lab, exact=True).last
            p = save_dl(ui, b.click, lab.replace(" ", ""))
            ok = False
            info = "没有下载"
            if p:
                data = p.read_bytes()
                info = f"{p.name} {len(data)} 字节"
                ok = p.suffix == ext and len(data) > 100
                if ext == ".pptx":
                    ok = ok and zipfile.is_zipfile(io.BytesIO(data))
                if ext == ".drawio":
                    ok = ok and (b"mxfile" in data or b"mxGraphModel" in data)
                if ext == ".svg":
                    ok = ok and b"<svg" in data
                if ext == ".png":
                    ok = ok and data[:4] == b"\x89PNG"
                if ext == ".pdf":
                    ok = ok and data[:4] == b"%PDF"
                if ext == ".py":
                    try:
                        compile(data.decode("utf-8"), p.name, "exec")
                    except SyntaxError as e:
                        ok, info = False, info + f"；Python 语法错：{e}"
                if ext == ".json":
                    try:
                        got["json"] = json.loads(data.decode("utf-8"))
                        ok = ok and "arch" in got["json"]
                    except Exception as e:   # noqa: BLE001
                        ok, info = False, info + f"；不是 JSON：{e}"
            rows.rec("F0420" if ext == ".json" else "F0419", f"导出区点“{lab}”", f"下载 {ext} 文件且能打开", info + "；" + t.locator("#nnExpMsg").inner_text()[:80], ok)
        # 导入：先换个模板，再导入刚才导出的 MLP-AE 结构
        if "json" in got:
            nn_load(t, "lstm_pred")
            jp = DATA_DIR / "nn_import_ok.json"
            jp.parent.mkdir(parents=True, exist_ok=True)
            jp.write_text(json.dumps(got["json"], ensure_ascii=False), encoding="utf-8")
            with ui.page.expect_file_chooser() as fc:
                exp.get_by_role("button", name="导入结构 JSON…").click()
            fc.value.set_files(str(jp))
            t.page.wait_for_timeout(2000)
            rows.rec("F0420", "换成 LSTM 模板后点“导入结构 JSON…”，选刚导出的 MLP-AE 结构", "提示“已导入结构。”，参数个数回到 MLP-AE 的值",
                     f"{t.locator('#nnMsg').inner_text()}；参数 {nn_params(t)}", nn_params(t) == IND.nn_params_template("mlp_ae"))
        bad = DATA_DIR / "nn_import_bad.json"
        bad.write_text("{这不是 JSON", encoding="utf-8")
        p0 = nn_params(t)
        with ui.page.expect_file_chooser() as fc:
            exp.get_by_role("button", name="导入结构 JSON…").click()
        fc.value.set_files(str(bad))
        t.page.wait_for_timeout(1500)
        m = t.locator("#nnMsg").inner_text()
        rows.rec(["F0420", "H065"], "导入一个坏的 JSON 文件", "中文提示“导入失败：…”说人话（不露英文异常原文），结构不变",
                 f"提示“{m}”；参数 {p0} → {nn_params(t)}", "导入失败" in m and not re.search(r"Unexpected token|JSON\.parse|SyntaxError|position \d", m) and nn_params(t) == p0)
    with part(ui, rows, ["F0401", "F0410", "F0411", "F0412", "F0413", "F0414", "F0415", "F0416", "F0417", "F0399", "F0400", "F0403", "F0404", "F0405"], "非法训练参数"):
        nn_load(t, "mlp_ae")
        nn_set(t, **fields)
        cases = [("nnNTrain", "10", "F0401", "训练样本 N"), ("nnNTrain", "100000", "F0401", "训练样本 N"), ("nnEpochs", "0", "F0410", "最多训练轮数"),
                 ("nnLr", "-1", "F0411", "学习率"), ("nnBatch", "1", "F0412", "小批量大小"), ("nnPatience", "0", "F0413", "早停耐心"),
                 ("nnWd", "-0.1", "F0414", "权重衰减"), ("nnSmooth", "0", "F0415", "EWMA 平滑 λ"), ("nnSmooth", "1.5", "F0415", "EWMA 平滑 λ"),
                 ("nnTarget", "5", "F0416", "目标 ARL₀"), ("nnSeed", "-1", "F0417", "随机种子"), ("nnPhi", "1.5", "F0399", "自相关 φ"),
                 ("nnCorr", "", "F0400", "变量间相关 ρ"), ("nnDelta", "", "F0403", "偏移大小 δ"), ("nnTau", "0", "F0404", "故障开始 τ"),
                 ("nnLen", "10", "F0405", "演示路径长度"), ("nnEpochs", "1e", "F0410", "最多训练轮数")]
        for fid, v, rid, lab in cases:
            nn_set(t, **fields)
            if fid == "nnPhi":
                nn_set(t, nnModel="ar1")   # φ 只在 AR(1) 时用到（iid 时框藏着、不检查）
            nn_set(t, **{fid: v})
            t.page.wait_for_timeout(400)
            btn = t.locator("#nnTrainBtn")
            if btn.is_disabled():
                err, m = True, (t.locator("#nnErrs").inner_text() + " " + t.locator("#nnMsg").inner_text()).strip()
            else:
                err, m = nn_train(t, 300)
            fe = field_error(t.locator(f"#{fid}"))
            bad_ = []
            if not err:
                bad_.append("没有报错，照样训练了（值被悄悄换掉？）")
            else:
                if not HAN.search(m):
                    bad_.append("报错不是中文")
                if INTERNAL.search(m) or re.search(r"\b(n_train|epochs|lr|batch|patience|weight_decay|smooth|target_arl0|seed|phi|corr|delta|tau|length)\b", m):
                    bad_.append("报错露出程序内部参数名")
                if not fe:
                    bad_.append("红字没有贴到这个框旁")
            rows.rec(rid, f"{lab}填“{v}”后点“训练并校准”", "报中文错、说清哪个框、贴在框旁", f"报错={err}：{m[:200]}；框旁：{fe or '（无）'}" + ("；" + "；".join(bad_) if bad_ else ""), not bad_)
        nn_set(t, **fields)
    with part(ui, rows, ["F0428"], "送到模拟页比较"):
        nn_set(t, **fields)
        err, m = nn_train(t)
        b = t.locator("#nnResult").get_by_role("button", name="送到模拟页比较")
        b.click()
        ui.page.wait_for_timeout(2500)
        page_now = ui.page.locator("main > section.tab:not(.hidden)").get_attribute("id")
        vals = ui.page.evaluate("() => [...document.querySelectorAll('#charts select')].map(s => s.value)")
        rows.rec("F0428", "训练完点“送到模拟页比较”", "跳到“单条路径与 ARL”页，图列表里多一行神经网络控制图（nn_custom）", f"当前页 {page_now}；图列表 {vals[:12]}",
                 page_now == "tab-sim" and any("nn" in str(v) for v in vals), ui.shot("送到模拟页"))
    rows.skip("H070", "带故障标签的数据里选自定义神经网络比较", "在“多图对比与故障定位”页（不是本组的页面），主流程用例 test_04 覆盖")


def test_nn_dataset(ui, rows):
    """神经网络：用数据集训练（第一列是序号、第二列是时间，默认不该勾它们）、第一阶段行数和训练比例、非法值"""
    rows.allow_400 = True
    rng = np.random.default_rng(2024122491)
    n = 400
    X = rng.multivariate_normal([5.0, 20.0], [[1.0, 0.6], [0.6, 1.0]], n)
    X[300:, 0] += 2.0
    path = _write(DATA_DIR / "nn_ds.csv", ["序号", "时间", "温度", "压力"],
                  [[i + 1, f"2024-01-01 {i // 60:02d}:{i % 60:02d}", f6(X[i, 0]), f6(X[i, 1])] for i in range(n)])
    name = "G2-神经网络数据"
    import_csv(ui, path, name)
    t = go(ui, "神经网络结构")
    expect(t.locator("#nnTpl")).to_be_visible(timeout=20000)
    nn_load(t, "mlp_ae")
    with part(ui, rows, ["F0397", "F0406", "F0407", "H067"], "选数据集"):
        t.locator("#nnSource").select_option(value="dataset")
        t.page.wait_for_timeout(600)
        sel = t.locator("#nnDs")
        v = sel.evaluate("(s, n) => { const o = [...s.options].find(o => o.textContent.trim().startsWith(n)); return o ? o.value : null; }", name)
        sel.select_option(value=v)
        sel.dispatch_event("change")
        t.page.wait_for_timeout(1000)
        picked = t.locator("#nnCols").evaluate("s => [...s.selectedOptions].map(o => o.value)")
        rows.rec(["F0406", "H067"], "训练数据选“数据集”、选第一列是序号的数据集，不动列", "默认只勾测量列（温度、压力里的），不勾序号、时间",
                 picked, bool(picked) and not set(picked) & {"序号", "时间"}, ui.shot("数据集-默认列"))
        t.locator("#nnCols").select_option(value=["温度", "压力"])
        t.locator("#nnCols").dispatch_event("change")
        t.page.wait_for_timeout(800)
        p = nn_params(t)
        want = IND.dense_params(16, 16) + 68 + 80 + IND.dense_params(16, 16)
        rows.rec("F0407", "监控的列选温度、压力两列", f"变量个数自动 = 2，参数个数 = {want}（自己算）", p, p == want)
    with part(ui, rows, ["F0408", "F0409"], "用数据集训练"):
        nn_set(t, nnPhase1="200", nnFrac="0.7", nnEpochs="15", nnTarget="", nnBudget="fast", nnSeed="2")
        err, m = nn_train(t)
        R = nn_result(t)
        rows.rec(["F0408", "F0409"], "第一阶段 200 行、其中 0.7 用于训练，点“训练并校准”", "出结果：训练 / 验证窗口个数对得上 200×0.7、有“第一阶段留出部分报警率”，目标 ARL₀ 默认 200（多变量）",
                 f"报错={err} {m[:120]}；{R}", not err and "第一阶段留出部分报警率" in R and num(R.get("目标 ARL₀", "")) == 200, ui.shot("数据集-训练结果", full_page=True))
        fa = R.get("首次报警（检测延迟）", "")
        rows.rec("F0408", "看首次报警", "有报警（第 301 行起温度上移 2σ；第 201–300 行在控段按 ARL₀ = 200 偶尔误报一次属正常）", fa or "（没有）", bool(fa))
        tw = R.get("训练 / 验证窗口", "")
        nn_ = [int(v) for v in re.findall(r"\d+", tw)]
        rows.rec("F0409", "看“训练 / 验证窗口”", "训练 + 验证窗口共 200×0.7 − 8 + 1 = 133 个（训练部分再分出验证集做早停）", tw,
                 len(nn_) >= 2 and abs(nn_[0] + nn_[1] - 133) <= 1)
    for fid, v, rid, lab in (("nnPhase1", "5", "F0408", "第一阶段行数"), ("nnPhase1", "400", "F0408", "第一阶段行数"), ("nnFrac", "0.1", "F0409", "其中用于训练"),
                             ("nnFrac", "1.5", "F0409", "其中用于训练")):
        with part(ui, rows, [rid], f"{lab}={v}"):
            nn_set(t, nnPhase1="200", nnFrac="0.7")
            nn_set(t, **{fid: v})
            t.page.wait_for_timeout(500)
            btn = t.locator("#nnTrainBtn")
            if btn.is_disabled():
                err, m = True, (t.locator("#nnErrs").inner_text() + " " + t.locator("#nnMsg").inner_text()).strip()
            else:
                err, m = nn_train(t, 300)
            rows.rec(rid, f"{lab}填“{v}”后训练", "报中文错（说清范围）", f"报错={err}：{m[:200]}", err and bool(HAN.search(m)) and not INTERNAL.search(m))
    with part(ui, rows, ["F0407"], "一列都不选"):
        nn_set(t, nnPhase1="200", nnFrac="0.7")
        t.locator("#nnCols").evaluate("s => { [...s.options].forEach(o => o.selected = false); s.dispatchEvent(new Event('change', {bubbles: true})); }")
        t.page.wait_for_timeout(500)
        btn = t.locator("#nnTrainBtn")
        if btn.is_disabled():
            err, m = True, t.locator("#nnMsg").inner_text()
        else:
            err, m = nn_train(t, 60)
        rows.rec("F0407", "监控的列一列都不选就点训练", "提示“请先选择数据集和要监控的列”", f"{err} {m}", err and "列" in m)


# ============================================================================ 可解释性设计
def xsel(t, sid):
    """可解释性页的下拉框：所在面板收起时先展开。"""
    loc = t.locator(f"#{sid}")
    show(loc)
    return loc


def xpl_click(t, bid, timeout=240):
    b = t.locator(f"#{bid}")
    show(b)
    b.click()
    wait_idle(b, timeout)


def test_explainability(ui, rows):
    """可解释性设计：统计量下拉、检查可分解性、数据集模式默认勾选的列、二次型 / MYT 分解和 numpy 对照、可解释模型、本机统计量面板"""
    rows.allow_400 = True
    rng = np.random.default_rng(2024122492)
    n, p1 = 300, 200
    C = np.array([[1.0, 0.5, 0.3], [0.5, 1.0, 0.4], [0.3, 0.4, 1.0]])
    X = rng.multivariate_normal([10, 20, 30], C, n)
    X[250:, 0] += 3.0
    path = _write(DATA_DIR / "xpl_ds.csv", ["序号", "time", "温度", "压力", "流量"],
                  [[i + 1, i * 10, f6(X[i, 0]), f6(X[i, 1]), f6(X[i, 2])] for i in range(n)])
    name = "G2-可解释数据"
    import_csv(ui, path, name)
    t = go(ui, "可解释性设计")
    expect(t.locator("#xplSource")).to_be_visible(timeout=20000)
    t.page.wait_for_timeout(1000)
    opts = t.locator("#xplSource").evaluate("s => [...s.options].map(o => [o.value, o.textContent.trim(), o.disabled])")
    rows.rec("F0430", "看“统计量”下拉框", "有 4 个常见统计量（T²、MEWMA、平方和、max）、我的控制图库、编辑区里的统计量", [o[1] for o in opts],
             sum(1 for o in opts if o[0].startswith("preset:")) == 4 and any(o[0] == "editor" for o in opts))
    with part(ui, rows, ["F0431"], "检查可分解性"):
        for key, want_cls, want_txt in (("preset:T2", "quadratic", "二次型"), ("preset:MAX", "general", "不可直接相加")):
            xsel(t, "xplSource").select_option(value=key)
            setv(t.locator("#xplDim"), 3)
            xpl_click(t, "xplCheckBtn")
            out = t.locator("#xplCheckOut").inner_text()
            err, m = msg_state(t.locator("#xplCheckMsg"))
            rows.rec("F0431", f"统计量选 {key[7:]}、p = 3，点“检查可分解性”", f"结论写“{want_txt}”，并列出可用的分解方法", f"报错={err} {m}；{out[:200]}",
                     not err and want_txt in out, ui.shot(f"检查-{key[7:]}"))
        xsel(t, "xplSource").select_option(value="preset:T2")
        xpl_click(t, "xplCheckBtn")
        mopts = t.locator("#xplMethod").evaluate("s => [...s.options].map(o => o.value)")
        rows.rec("F0431", "T² 检查后看“分解方法”下拉", "有二次型分解、MYT 分解、Shapley", mopts, {"quadratic", "myt"} <= set(mopts))
    with part(ui, rows, ["H071"], "数据集模式默认勾选"):
        xsel(t, "xplData").select_option(value="dataset")
        t.page.wait_for_timeout(600)
        sel = xsel(t, "xplDataset")
        v = sel.evaluate("(s, n) => { const o = [...s.options].find(o => o.textContent.trim().startsWith(n)); return o ? o.value : null; }", name)
        sel.select_option(value=v)
        sel.dispatch_event("change")
        t.page.wait_for_timeout(800)
        picked = t.locator("#xplColumns input:checked").evaluate_all("a => a.map(i => i.value)")
        rows.rec("H071", "来源选“我的数据集”、选第一列是序号、第二列是 time 的数据集，不动列", "只勾温度、压力、流量；不勾序号、time", picked,
                 set(picked) == {"温度", "压力", "流量"}, ui.shot("可解释-默认列"))
        t.locator("#xplColumns input").evaluate_all("a => a.forEach(i => { i.checked = ['温度', '压力', '流量'].includes(i.value); })")
        setv(t.locator("#xplPhase1"), p1)
    def alarm_tables():
        """报警时刻下拉的每个选项 → (t, {变量: 贡献})。"""
        out = t.locator("#xplDecOut")
        sel = out.locator("select").last
        res = []
        if not sel.count():
            return res
        n_opt = sel.evaluate("s => s.options.length")
        for i in range(min(n_opt, 4)):
            sel.select_option(index=i)
            t.page.wait_for_timeout(200)
            tt = int(re.search(r"t\s*=\s*(\d+)", sel.evaluate("s => s.options[s.selectedIndex].textContent")).group(1))
            tb = table_rows(out, "变量")
            if tb:
                res.append((tt, {r[0]: num(r[1]) for r in tb[-1][1:]}))
        return res
    names = ["温度", "压力", "流量"]
    with part(ui, rows, ["F0433"], "二次型分解与 numpy 对照"):
        xsel(t, "xplSource").select_option(value="preset:T2")
        xpl_click(t, "xplCheckBtn")
        xsel(t, "xplMethod").select_option(value="quadratic")
        xpl_click(t, "xplDecBtn")
        err, m = msg_state(t.locator("#xplDecMsg"))
        al = alarm_tables()
        bad = []
        for tt, cont in al:
            ref = IND.t2_and_myt(X, p1, tt, [0, 1, 2])
            got_sum = sum(cont.values())
            if abs(got_sum - ref["t2"]) > 0.01 * ref["t2"] + 0.01:
                bad.append(f"t={tt}：贡献合计 {got_sum:.4g}，numpy 算的 T² = {ref['t2']:.4g}")
            for j, nm in enumerate(names):
                if nm in cont and abs(cont[nm] - ref["quad"][j]) > 0.01 * abs(ref["t2"]) + 0.01:
                    bad.append(f"t={tt} {nm}：显示 {cont[nm]:.4g}，numpy {ref['quad'][j]:.4g}")
        rows.rec("F0433", "T²、数据集（第一阶段 200 行）、二次型分解，点“分解”，逐个报警时刻看各变量贡献",
                 "贡献 = (x−μ)ⱼ·[S⁻¹(x−μ)]ⱼ，合计 = T²（numpy 按第一阶段均值、样本协方差算，容差 1%）",
                 f"报错={err} {m[:100]}；看了 {len(al)} 个报警；{bad[:4] or '都对得上'}", not err and bool(al) and not bad, ui.shot("二次型分解", full_page=True))
        tops = [max(c, key=c.get) for tt, c in al if tt > 252]
        top_ok = bool(tops) and tops.count("温度") > len(tops) / 2
        rows.rec("F0433", "第 251 行起温度上移 3σ：看偏移后报警点上贡献最大的变量", "多数报警点是温度（个别点别的变量偶然更大属正常）", [(tt, max(c, key=c.get)) for tt, c in al], top_ok)
        head = rs_head(ui.page, "xplDec")
        rows.rec("H072", "看分解结果上方“本结果：”", "写数据来源（数据集名）、列、统计量（T²）和分解方法", head or "（没有）",
                 bool(head) and name in head and ("T²" in head or "Hotelling" in head))
    with part(ui, rows, ["F0432"], "MYT 分解与 numpy 对照"):
        xsel(t, "xplMethod").select_option(value="myt")
        t.locator("#xplMethod").dispatch_event("change")
        setv(t.locator("#xplOrder"), "x2, x1, x3")
        xpl_click(t, "xplDecBtn")
        al = alarm_tables()
        bad = []
        for tt, cont in al:
            ref = IND.t2_and_myt(X, p1, tt, [1, 0, 2])
            want = dict(zip(["压力", "温度", "流量"], ref["myt"]))
            for nm, w in want.items():
                if nm in cont and abs(cont[nm] - w) > 0.01 * ref["t2"] + 0.01:
                    bad.append(f"t={tt} {nm}：显示 {cont[nm]:.4g}，numpy MYT 项 {w:.4g}")
            if abs(sum(cont.values()) - ref["t2"]) > 0.01 * ref["t2"] + 0.01:
                bad.append(f"t={tt}：合计 {sum(cont.values()):.4g} ≠ T² {ref['t2']:.4g}")
        rows.rec("F0432", "分解方法选 MYT、顺序填“x2, x1, x3”，点“分解”",
                 "第一项 = (x₂−μ₂)²/s₂₂（压力），后面是条件项；合计 = T²（numpy 对照，容差 1%）", f"看了 {len(al)} 个报警；{bad[:4] or '都对得上'}",
                 bool(al) and not bad, ui.shot("MYT 分解"))
        setv(t.locator("#xplOrder"), "x9, abc")
        xpl_click(t, "xplDecBtn")
        err, m = msg_state(t.locator("#xplDecMsg"))
        rows.rec("F0432", "MYT 顺序填“x9, abc”（不存在的变量）", "报中文错，说清顺序要写 x1–x3", f"报错={err}：{m[:160]}", err and bool(HAN.search(m)))
    with part(ui, rows, ["F0434"], "可解释模型"):
        for mdl in ("attn_pred", "sparse_ae"):
            xsel(t, "xplModel").select_option(value=mdl)
            t.locator("#xplModel").dispatch_event("change")
            setv(t.locator("#xplEpochs"), 100)
            xpl_click(t, "xplModelBtn", 400)
            err, m = msg_state(t.locator("#xplModelMsg"))
            out = t.locator("#xplModelOut").inner_text()
            ep = re.search(r"实际训练\s*(\d+)\s*轮", out)
            rows.rec("F0434", f"模型选 {mdl}、训练轮数 100，点“训练并解释”", "出权重图、统计量与控制限、报警点的解释；写明实际训练轮数（≤100）",
                     f"报错={err} {m[:100]}；{out[:160]}", not err and bool(ep) and int(ep.group(1)) <= 100, ui.shot(f"模型-{mdl}", full_page=True))
        setv(t.locator("#xplEpochs"), "2.5")
        xpl_click(t, "xplModelBtn", 60)
        err, m = msg_state(t.locator("#xplModelMsg"))
        rows.rec("F0434", "训练轮数填 2.5", "报中文错“须为整数”", f"报错={err}：{m[:160]}", err and bool(HAN.search(m)))
    with part(ui, rows, ["F0435", "F0436"], "本机统计量面板"):
        hint = t.locator("#xplSlHint").inner_text()
        dis = t.locator("#xplSlBtn").is_disabled()
        rows.rec("F0436", "看“四、本机统计量”（这台测试机没有装诊断插件）", "按钮不可点，提示说明要把插件放进本机插件文件夹", f"按钮不可点={dis}；提示：{hint[:160]}",
                 dis and "插件" in hint)
        rows.rec("F0435", "“冷启动故障库”勾选框", "没有支持冷启动的统计量时不可勾", f"不可勾={t.locator('#xplSlCold').is_disabled()}", t.locator("#xplSlCold").is_disabled())
        rows.skip(["F0435", "F0436"], "装了带诊断功能的本机插件后“监控并诊断”", "测试机不放用户私有插件（仓库公开，插件不上传）")
    leaks = object_leaks(t)
    rows.rec("F0430", "整页查“[object …]”“undefined”“NaN”", "没有", leaks or "没有", not leaks)


# ============================================================================ 优化设计
def opt_run(t, timeout=300):
    b = t.locator("#optRun")
    show(b)
    b.click()
    wait_idle(b, timeout)
    return msg_state(t.locator("#optMsg"))


def opt_design(t):
    """“各方法找到的设计”表 → (表头, 行列表)。"""
    tb = table_rows(t.locator("#optOut"), "方法")
    return (tb[0][0], tb[0][1:]) if tb else ([], [])


def opt_set(t, **kv):
    for k, v in kv.items():
        el = t.locator(f"#{k}")
        show(el)
        tag = (el.evaluate("e => e.tagName + ':' + (e.type || '')") or "").upper()
        if tag.startswith("SELECT"):
            el.select_option(value=str(v))
        elif tag.endswith("CHECKBOX"):
            el.set_checked(bool(v))
        else:
            setv(el, v)


def test_optimization(ui, rows):
    """优化设计：EWMA / CUSUM 统计设计（马尔可夫链自己重算）、蒙特卡洛核对、区间平均、经济设计（Lorenzen–Vance 自己算）、约束、非法输入、旧结果"""
    rows.allow_400 = True
    t = go(ui, "优化设计")
    expect(t.locator("#optProblem")).to_be_visible(timeout=20000)
    page_desc = t.locator(".pagehead").inner_text()
    rows.rec(["H120", "H121"], "看页面顶部说明", "说清优化设计是干什么的（统计设计 / 经济设计各是什么、和控制图怎么结合）", page_desc[:200],
             "统计设计" in page_desc and "经济设计" in page_desc and "ARL" in page_desc)
    with part(ui, rows, ["F0564", "F0565", "F0566", "F0568", "F0588", "F0589", "F0590", "F0591", "F0592", "F0595", "F0596", "F0597", "F0598", "F0599", "H123", "H124"], "EWMA 统计设计（默认）"):
        opt_set(t, optProblem="statistical", optChart="ewma", optDelta="1", optArl0="370", optBudget="300", optSeed="1",
                optM_ga=True, optM_pso=True, optM_sa=True, optM_grid=True, optM_bo=True, optM_ga_gp=False, optM_pso_gp=False)
        err, m = opt_run(t)
        hd, rs = opt_design(t)
        ui.shot("EWMA统计设计", full_page=True)
        rows.rec("F0597", "默认设置（EWMA、δ = 1、ARL₀ ≥ 370，5 种方法）点“开始优化”", "出“各方法找到的设计”表，每种方法一行加“常用设计（参照）”",
                 f"报错={err} {m[:120]}；表头 {hd}；{len(rs)} 行", not err and len(rs) >= 6)
        ci = {h: i for i, h in enumerate(hd)}
        bad, seen = [], []
        best = None
        for r in rs:
            try:
                lam, L = num(r[ci["λ"]]), num(r[ci["L"]])
                arl1, arl0 = num(r[ci["ARL1"]]), num(r[ci["ARL0"]])
            except (KeyError, IndexError):
                bad.append(f"表头里找不到 λ / L / ARL1 / ARL0：{hd}")
                break
            if not np.isfinite(lam):
                continue
            a0, a1 = IND.ewma_arl(lam, L, 0.0), IND.ewma_arl(lam, L, 1.0)
            seen.append(f"{r[0]}: λ={lam}, L={L} → 自己算 ARL0 {a0:.1f} / ARL1 {a1:.3f}，表里 {arl0} / {arl1}")
            if abs(a0 - arl0) > 0.01 * a0 or abs(a1 - arl1) > 0.01 * a1:
                bad.append(f"{r[0]}：λ={lam}, L={L}，表里 ARL0={arl0}、ARL1={arl1}，马尔可夫链自己算 {a0:.2f} / {a1:.3f}")
            feas = r[ci.get("满足约束", -1)] if "满足约束" in ci else ""
            if feas == "是" and a0 < 370 * 0.995:
                bad.append(f"{r[0]}：写“满足约束”，但自己算 ARL0 = {a0:.1f} < 370")
            if not r[0].startswith("常用") and feas == "是" and (best is None or arl1 < best[1]):
                best = (r[0], arl1)
        rows.rec(["F0564", "F0565", "F0566", "F0568", "F0588", "F0589", "F0590", "F0591", "F0592"],
                 "逐行把每种方法找到的 λ、L 代进自己写的 EWMA 马尔可夫链（Lucas & Saccucci，301 个状态）", "ARL0、ARL1 与表里一致（1% 内），写“满足约束”的 ARL0 ≥ 370",
                 "；".join(bad[:4]) or "；".join(seen[:3]), bool(seen) and not bad)
        ref = [r for r in rs if r[0].startswith("常用")]
        if best and ref:
            ra1 = num(ref[0][ci["ARL1"]])
            rows.rec("H123", "比较最好的方法和“常用设计（参照）”的 ARL1", "最优设计的 ARL1 不比常用设计差（同一 ARL0 约束下）", f"最好：{best}；常用：{ra1}", best[1] <= ra1 * 1.001)
            # 文献：δ = 1、ARL0 = 370 的最优 EWMA 约 λ ≈ 0.1–0.15，ARL1 ≈ 9.5–10.5（Lucas & Saccucci 1990 图表）
            rows.rec("H123", "最好的 ARL1 和文献对照", "约 9.5–10.5（Lucas & Saccucci 1990，δ = 1、ARL0 = 370）", best[1], 9.3 <= best[1] <= 10.6)
        n_fig = t.locator("#optOut .figure").count()
        titles = [f["title"] for f in figures(t.locator("#optOut"))]
        rows.rec(["F0598", "F0599"], "看结果里的图", "收敛曲线、目标函数地形、ARL 曲线", titles, any("收敛" in x for x in titles) and any("ARL 曲线" in x for x in titles))
        for i, ttl in enumerate(titles[:2]):
            pth = export_svg(ui, t.locator("#optOut .figure").nth(i), f"opt{i}")
            rows.rec("F0598" if i == 0 else "F0599", f"图「{ttl[:20]}」导出 ▾ → SVG", "下载 SVG", pth.name if pth else "没有下载", bool(pth) and "<svg" in pth.read_text(encoding="utf-8", errors="replace"))
        sur = t.locator("#optOut details").filter(has_text="代理模型")
        rows.rec(["F0602", "F0603", "F0604"], "选了贝叶斯优化时看“代理模型（高斯过程）”", "有 GP 剖面图和留一法预测–实测图", f"有代理模型块={sur.count() > 0}；图 {n_fig} 张",
                 sur.count() > 0 and sur.first.locator(".figure").count() >= 2)
        if sur.count() and sur.first.locator(".figure").count() >= 2:
            for k, rid in ((0, "F0603"), (sur.first.locator(".figure").count() - 1, "F0604")):
                pth = export_svg(ui, sur.first.locator(".figure").nth(k), f"gp{k}")
                rows.rec(rid, "代理模型的图导出 SVG", "下载 SVG", pth.name if pth else "没有下载", bool(pth))
        head = rs_head(ui.page, "opt")
        rows.rec("H124", "看结果上方“本结果：”", "写问题、图种和约束（EWMA、δ = 1、ARL₀ ≥ 370）", head or "（没有）", "EWMA" in head and "370" in head)
        tail = t.locator("#optOut").inner_text()
        rows.rec(["F0595", "F0596"], "结果最后一行写随机种子和预算", "随机种子 1，每种方法最多评价 300 次", tail[-120:], "随机种子 1" in tail and "300" in tail)
    with part(ui, rows, ["F0595", "F0596"], "同种子可复现"):
        hd1, rs1 = opt_design(t)
        err, m = opt_run(t)
        hd2, rs2 = opt_design(t)
        a = [r[:3] for r in rs1]
        b = [r[:3] for r in rs2]
        rows.rec("F0596", "同样设置、同一随机种子再算一次", "各方法找到的 λ、L 完全一样", "一样" if a == b else f"第一次 {a[:3]}；第二次 {b[:3]}", a == b and bool(a))
    with part(ui, rows, ["F0574"], "蒙特卡洛核对"):
        opt_set(t, optVerify=True, optM_ga=False, optM_pso=False, optM_sa=False, optM_bo=False, optM_grid=True)
        err, m = opt_run(t, 400)
        tb = table_rows(t.locator("#optOut"), "偏移 δ")
        zs = [num(r[4]) for r in tb[0][1:]] if tb else []
        rows.rec("F0574", "勾“用蒙特卡洛模拟核对最优设计”、只选网格搜索", "出“蒙特卡洛核对”表，各偏移下 |z| < 3（模拟与马尔可夫链在抽样误差内）",
                 f"报错={err} {m[:80]}；z = {zs}", not err and bool(zs) and all(abs(z) < 3 for z in zs if np.isfinite(z)), ui.shot("蒙特卡洛核对"))
        opt_set(t, optVerify=False)
    with part(ui, rows, ["F0567", "H122"], "区间平均与非法偏移上限"):
        opt_set(t, optDeltaHi="2")
        err, m = opt_run(t)
        head = rs_head(ui.page, "opt")
        rows.rec("F0567", "偏移上限填 2（按 1–2σ 区间平均优化）", "算出结果；“本结果”写 δ = 1–2", f"报错={err} {m[:80]}；{head}", not err and "1–2" in head)
        opt_set(t, optDeltaHi="0.5")
        err, m = opt_run(t)
        note = rs_note(ui.page, "opt")
        dim = t.locator("#optOut").evaluate("e => e.classList.contains('rs-stale')")
        rows.rec(["F0567", "H122"], "偏移上限填 0.5（比 δ = 1 小），点“开始优化”", "报中文错；旧结果仍标“这是上一次输入的结果”、变灰",
                 f"报错={err}：{m[:120]}；提示条：{note or '（无）'}；变灰={dim}", err and bool(HAN.search(m)) and bool(note) and dim, ui.shot("偏移上限非法"))
        opt_set(t, optDeltaHi="")
    with part(ui, rows, ["F0569", "F0570", "F0571", "F0572", "F0573"], "搜索范围"):
        opt_set(t, optB1lo="0.2", optB1hi="0.4", optB2lo="2", optB2hi="3.5")
        err, m = opt_run(t)
        hd, rs = opt_design(t)
        ci = {h: i for i, h in enumerate(hd)}
        lams = [num(r[ci["λ"]]) for r in rs if not r[0].startswith("常用") and "λ" in ci]
        rows.rec(["F0569", "F0570", "F0571", "F0572", "F0573"], "展开“参数搜索范围”，λ 0.2–0.4、L 2–3.5", "每种方法找到的 λ 都在 0.2–0.4 内",
                 f"报错={err} {m[:80]}；λ = {lams}", not err and bool(lams) and all(0.2 - 1e-9 <= v <= 0.4 + 1e-9 for v in lams))
        opt_set(t, optB1lo="0.5", optB1hi="0.1")
        err, m = opt_run(t)
        rows.rec("F0570", "λ 下限 0.5 > 上限 0.1", "报中文错", f"报错={err}：{m[:120]}", err and bool(HAN.search(m)))
        opt_set(t, optB1lo="", optB1hi="", optB2lo="", optB2hi="")
    with part(ui, rows, ["F0565"], "CUSUM 统计设计"):
        opt_set(t, optChart="cusum", optM_grid=True, optM_ga=True)
        err, m = opt_run(t)
        hd, rs = opt_design(t)
        ci = {h: i for i, h in enumerate(hd)}
        bad, seen = [], []
        for r in rs:
            if "k" not in ci or "h" not in ci:
                bad.append(f"表头里找不到 k / h：{hd}")
                break
            k, h = num(r[ci["k"]]), num(r[ci["h"]])
            if not np.isfinite(k):
                continue
            a0, a1 = IND.cusum_arl_two_sided(k, h, 0.0), IND.cusum_arl_two_sided(k, h, 1.0)
            arl0, arl1 = num(r[ci["ARL0"]]), num(r[ci["ARL1"]])
            seen.append(f"{r[0]}: k={k}, h={h} → {a0:.1f} / {a1:.3f}；表 {arl0} / {arl1}")
            if abs(a0 - arl0) > 0.015 * a0 or abs(a1 - arl1) > 0.015 * a1:
                bad.append(f"{r[0]}：k={k}, h={h}，表里 ARL0={arl0}、ARL1={arl1}，Brook–Evans 自己算 {a0:.2f} / {a1:.3f}")
        rows.rec("F0565", "控制图选 CUSUM，点“开始优化”，把每行的 k、h 代进自己写的 Brook–Evans 马尔可夫链（双侧合成）", "ARL0、ARL1 与表里一致（1.5% 内）",
                 "；".join(bad[:4]) or "；".join(seen[:3]), bool(seen) and not bad, ui.shot("CUSUM统计设计", full_page=True))
        opt_set(t, optChart="ewma")
    with part(ui, rows, ["F0566", "F0568", "F0595", "F0596", "F0588"], "统计设计非法输入"):
        for fid, v, rid, lab in (("optDelta", "", "F0566", "偏移 δ"), ("optDelta", "-1", "F0566", "偏移 δ"), ("optDelta", "1e", "F0566", "偏移 δ"),
                                 ("optArl0", "5", "F0568", "受控 ARL0"), ("optArl0", "", "F0568", "受控 ARL0"), ("optBudget", "5", "F0595", "评价次数"),
                                 ("optBudget", "2.5", "F0595", "评价次数"), ("optSeed", "-1", "F0596", "随机种子")):
            opt_set(t, optDelta="1", optArl0="370", optBudget="200", optSeed="1")
            opt_set(t, **{fid: v})
            err, m = opt_run(t)
            bad_ = []
            if not err:
                bad_.append("没有报错，照样算了")
            elif not HAN.search(m) or INTERNAL.search(m) or re.search(r"\b(delta|arl0|budget|seed|bounds)\b", m):
                bad_.append("报错不是中文或露出程序参数名")
            rows.rec(rid, f"{lab}填“{v}”后点“开始优化”", "报中文错、说清哪个框", f"报错={err}：{m[:160]}" + ("；" + "；".join(bad_) if bad_ else ""), not bad_)
        opt_set(t, optDelta="1", optArl0="370", optBudget="200", optSeed="1",
                optM_ga=False, optM_pso=False, optM_sa=False, optM_grid=False, optM_bo=False, optM_ga_gp=False, optM_pso_gp=False)
        err, m = opt_run(t, 30)
        rows.rec("F0588", "一种优化方法都不勾就点“开始优化”", "提示“请至少选一种优化方法”", f"{err} {m}", "至少选一种" in m)
    with part(ui, rows, ["F0593", "F0594"], "GP 代理辅助"):
        opt_set(t, optM_ga_gp=True, optM_pso_gp=True, optBudget="200")
        err, m = opt_run(t, 400)
        hd, rs = opt_design(t)
        names = [r[0] for r in rs]
        rows.rec(["F0593", "F0594"], "只勾 GP 代理辅助遗传算法、GP 代理辅助粒子群", "两行结果（GP 代理辅助…），图例里写“虚线”", names,
                 sum(1 for x in names if "GP" in x or "代理" in x) >= 2)
    with part(ui, rows, ["F0564", "F0575", "F0576", "F0577", "F0578", "F0579", "F0580", "F0581", "F0582", "F0583", "F0600", "F0601", "F0606", "F0605"], "X̄ 经济设计"):
        opt_set(t, optProblem="economic", optEconChart="xbar", optNmax="30", optMinArl0="", optMaxArl1="", optBudget="300", optSeed="1",
                optM_ga=True, optM_pso=True, optM_sa=False, optM_grid=True, optM_bo=False, optM_ga_gp=False, optM_pso_gp=False)
        P = {}
        for k in ["theta", "delta", "E", "T0", "T1", "T2", "C0", "C1", "Y", "W", "a", "b", "gamma1", "gamma2"]:
            P[k] = float(t.locator(f"#optE_{k}").input_value())
        rows.rec(["F0605", "F0606"], "看经济设计的 14 个参数框", "都有默认值（θ = 0.05、δ = 2 …）、标签看得懂", P, len(P) == 14 and P["theta"] == 0.05)
        err, m = opt_run(t)
        hd, rs = opt_design(t)
        ci = {h: i for i, h in enumerate(hd)}
        ui.shot("X̄经济设计", full_page=True)
        bad, seen = [], []
        for r in rs:
            try:
                n_, h_, L_ = num(r[ci["n"]]), num(r[ci["h"]]), num(r[ci["L"]])
                cost = num(r[ci["每小时费用"]])
            except (KeyError, IndexError):
                bad.append(f"表头里找不到 n / h / L / 每小时费用：{hd}")
                break
            if not np.isfinite(n_):
                continue
            ref = IND.xbar_lv_cost(int(round(n_)), h_, L_, P)
            seen.append(f"{r[0]}: n={n_:g}, h={h_}, L={L_} → 自己算 {ref['cost']:.4f}，表里 {cost}")
            # 表里 h 显示 3 位小数、L 4 位：按显示值重算，容差 0.2%
            if abs(ref["cost"] - cost) > 0.002 * ref["cost"]:
                bad.append(f"{r[0]}：n={n_:g}, h={h_}, L={L_}，表里每小时费用 {cost}，Lorenzen–Vance 自己算 {ref['cost']:.4f}")
        rows.rec(["F0564", "F0575"], "要优化的问题选“经济设计”、X̄ 图，点“开始优化”，把每行的 n、h、L 代进自己写的 Lorenzen–Vance 公式",
                 "每小时费用一致（0.2% 内）", "；".join(bad[:4]) or "；".join(seen[:3]), bool(seen) and not bad)
        kv = {}
        for tb in table_rows(t.locator("#optOut"), "指标"):
            kv.update({r[0]: num(r[1]) for r in tb[1:]})
        best = [r for r in rs if not r[0].startswith("常用")]
        if kv and best:
            bb = min(best, key=lambda r: num(r[ci["每小时费用"]]))
            ref = IND.xbar_lv_cost(int(round(num(bb[ci["n"]]))), num(bb[ci["h"]]), num(bb[ci["L"]]), P)
            # 表里 α 只显示 4 位小数：容差取显示精度的一半
            ok = (abs(kv.get("第一类错误 α", -1) - ref["alpha"]) <= 0.002 * ref["alpha"] + 5.1e-5 and abs(kv.get("检出概率 1−β", -1) - ref["power"]) <= 1e-3
                  and abs(kv.get("ARL0", -1) - ref["arl0"]) <= 0.002 * ref["arl0"] + 0.05)
            rows.rec("F0575", "看最优设计的“指标”表：α、1−β、ARL0", f"α = 2Φ(−L) = {ref['alpha']:.5g}，1−β = Φ(−L+δ√n)+Φ(−L−δ√n) = {ref['power']:.4f}，ARL0 = 1/α = {ref['arl0']:.2f}",
                     {k: kv.get(k) for k in ("第一类错误 α", "检出概率 1−β", "ARL0", "ARL1")}, ok)
        nmax_ok = all(num(r[ci["n"]]) <= 30 for r in rs if "n" in ci and np.isfinite(num(r[ci["n"]])))
        rows.rec("F0576", "n 最大到 30", "所有设计 n ≤ 30", [r[ci["n"]] for r in rs] if "n" in ci else hd, nmax_ok)
        titles = [f["title"] for f in figures(t.locator("#optOut"))]
        rows.rec(["F0600", "F0601"], "看经济设计的图", "有“费用随抽样间隔 h 的变化”“费用随样本量 n 的变化”", titles,
                 any("抽样间隔" in x for x in titles) and any("样本量 n" in x for x in titles))
        for i, ttl in enumerate(titles):
            if "抽样间隔" in ttl or "样本量 n" in ttl:
                pth = export_svg(ui, t.locator("#optOut .figure").nth(i), f"econ{i}")
                rows.rec("F0600" if "抽样间隔" in ttl else "F0601", f"图「{ttl[:20]}」导出 SVG", "下载 SVG", pth.name if pth else "没有下载", bool(pth))
        # 约束
        opt_set(t, optMinArl0="1000", optMaxArl1="1.5")
        err, m = opt_run(t)
        hd, rs = opt_design(t)
        ci = {h: i for i, h in enumerate(hd)}
        okc = []
        for r in rs:
            if r[0].startswith("常用") or "ARL0" not in ci:
                continue
            feas = r[ci.get("满足约束")] if "满足约束" in ci else ""
            a0, a1 = num(r[ci["ARL0"]]), num(r[ci["ARL1"]])
            if feas == "是":
                okc.append(a0 >= 1000 * 0.999 and a1 <= 1.5 * 1.001)
        rows.rec(["F0577", "F0578"], "要求 ARL0 至少 1000、ARL1 至多 1.5", "写“满足约束”的设计 ARL0 ≥ 1000、ARL1 ≤ 1.5", f"报错={err} {m[:80]}；{[(r[0], r[ci['ARL0']] if 'ARL0' in ci else '', r[ci['ARL1']] if 'ARL1' in ci else '') for r in rs][:5]}",
                 not err and bool(okc) and all(okc))
        opt_set(t, optMinArl0="", optMaxArl1="", optHlo="0.5", optHhi="1", optLlo="2.5", optLhi="3")
        err, m = opt_run(t)
        hd, rs = opt_design(t)
        ci = {h: i for i, h in enumerate(hd)}
        inb = [(num(r[ci["h"]]), num(r[ci["L"]])) for r in rs if not r[0].startswith("常用") and "h" in ci]
        rows.rec(["F0579", "F0580", "F0581", "F0582", "F0583"], "h 范围 0.5–1、L 范围 2.5–3", "所有方法的 h 在 0.5–1、L 在 2.5–3 内", inb,
                 bool(inb) and all(0.5 - 1e-6 <= a <= 1 + 1e-6 and 2.5 - 1e-6 <= b <= 3 + 1e-6 for a, b in inb))
        opt_set(t, optHlo="", optHhi="", optLlo="", optLhi="")
        for fid, v, rid in (("optNmax", "1", "F0576"), ("optNmax", "1e", "F0576"), ("optE_theta", "-1", "F0606"), ("optE_C1", "", "F0606")):
            opt_set(t, **{fid: v})
            err, m = opt_run(t)
            rows.rec(rid, f"{fid} 填“{v}”", "报中文错（或空着用默认值并写明）", f"报错={err}：{m[:160]}", (err and bool(HAN.search(m)) and not INTERNAL.search(m)) or (v == "" and not err))
            opt_set(t, optNmax="30", optE_theta="0.05", optE_C1="100")
    with part(ui, rows, ["F0575", "F0584", "F0585", "F0586", "F0587"], "EWMA 经济设计"):
        opt_set(t, optEconChart="ewma", optP1lo="0.05", optP1hi="0.5", optP2lo="2", optP2hi="3.5", optM_grid=False, optM_ga=True, optM_pso=False)
        err, m = opt_run(t, 400)
        hd, rs = opt_design(t)
        ci = {h: i for i, h in enumerate(hd)}
        lam = [num(r[ci["λ"]]) for r in rs if "λ" in ci and not r[0].startswith("常用")]
        rows.rec(["F0575", "F0584", "F0585", "F0586", "F0587"], "经济设计选 EWMA 图，λ 范围 0.05–0.5、L 范围 2–3.5", "出结果，λ 在范围内，标题写“EWMA 图经济设计”",
                 f"报错={err} {m[:80]}；表头 {hd}；λ = {lam}", not err and bool(lam) and all(0.05 - 1e-9 <= v <= 0.5 + 1e-9 for v in lam) and "EWMA" in t.locator("#optOut h2").first.inner_text())
    leaks = object_leaks(t)
    rows.rec("F0597", "整页查“[object …]”“undefined”“NaN”", "没有", leaks or "没有", not leaks)


# ============================================================================ 英文界面
@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_design_pages_english(ui, lang, rows):
    """英文界面：神经网络结构、可解释性设计、优化设计三页的可见文字、aria-label/title/placeholder 残留中文"""
    from g2util import open_settings
    from helpers import tab as _tab
    for zh, key, ids in (("神经网络结构", "nn", ["F0388", "F0419"]), ("可解释性设计", "explain", ["F0430", "F0431"]), ("优化设计", "opt", ["F0564", "F0597"])):
        with part(ui, rows, ids, f"英文-{zh}"):
            t = go(ui, zh)   # go() 按侧栏按钮的 data-tab 找（英文界面也行；收在“更多”里的先展开）
            ui.page.wait_for_timeout(1500)
            leaks = text_leaks(t)
            al = attr_leaks(t)
            so = t.evaluate("s => { const out = []; s.querySelectorAll('select:not([data-ds]):not(#nnDs):not(#xplDataset):not(#nnCols)').forEach(sel => [...sel.options].forEach(o => { if (/[\\u4e00-\\u9fff]/.test(o.textContent)) out.push((sel.id||'?') + ': ' + o.textContent.trim().slice(0, 40)); })); return out.slice(0, 20); }")
            rows.rec(ids, f"英文界面打开“{zh}”页", "没有残留中文（可见文字、属性、下拉选项）", f"文字：{leaks}；属性：{al}；下拉：{so}",
                     not leaks and not al and not so, ui.shot(f"英文-{zh}", full_page=True))
