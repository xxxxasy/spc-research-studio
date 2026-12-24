"""报告正文草稿（按固定规则写，不联网）。

输入是报告页里收集的各项结果：每项的标题、智能解读（结论、判断依据、主要发现、注意事项、下一步建议）
和当时的计算设置（接口与参数）。输出“方法”“结果”“讨论与注意事项”三段文字，供研究者修改后写进论文或报告。
这里只复述已算出的结论和设置，不另外计算，也不编造数字。
"""
from typing import Any, Dict, List, Optional

from .api import InputError
from .store import STORE

MAX_ITEMS = 100
MAX_LINE = 600

CHARTS = {
    "imr": ("单值-移动极差（I-MR）图", "individuals and moving range (I-MR) chart"),
    "mr": ("移动极差图", "moving range chart"),
    "xbar_r": ("均值-极差（X̄-R）图", "X̄-R chart"),
    "xbar_s": ("均值-标准差（X̄-S）图", "X̄-S chart"),
    "zmr": ("Z-MR 图", "Z-MR chart"),
    "p": ("P 图", "P chart"), "np": ("NP 图", "NP chart"), "u": ("U 图", "U chart"), "c": ("C 图", "C chart"),
    "laney_p": ("Laney P′ 图", "Laney P′ chart"), "laney_u": ("Laney U′ 图", "Laney U′ chart"),
    "run": ("运行图", "run chart"), "pareto": ("帕累托图", "Pareto chart"),
}
RULES = {"1": ("仅用超出控制限判异", "only the beyond-limits rule"),
         "we": ("西方电气（Western Electric）判异规则", "the Western Electric rules"),
         "nelson": ("Nelson 全部 8 条判异规则", "all eight Nelson rules")}
TESTS = {
    "t_one": ("单样本 t 检验", "one-sample t test"), "t_two": ("双样本 t 检验", "two-sample t test"),
    "t_paired": ("配对 t 检验", "paired t test"), "prop_one": ("单比例检验", "one-proportion test"),
    "prop_two": ("双比例检验", "two-proportion test"), "var_one": ("单方差检验", "one-variance test"),
    "var_two": ("双方差检验", "two-variance test"), "anova": ("单因子方差分析", "one-way ANOVA"),
    "levene": ("等方差检验（多组）", "test for equal variances"), "sign": ("符号检验", "sign test"),
    "welch_anova": ("Welch 方差分析", "Welch's ANOVA"),
    "wilcoxon": ("Wilcoxon 符号秩检验", "Wilcoxon signed-rank test"), "mann_whitney": ("Mann-Whitney 检验", "Mann-Whitney test"),
}
MODELS = {"regression": ("回归（趋势与季节项）", "regression with trend and seasonal terms"),
          "arima": ("ARIMA", "ARIMA"), "holt_winters": ("Holt-Winters 指数平滑", "Holt-Winters exponential smoothing"),
          "gm11": ("灰色 GM(1,1)", "grey GM(1,1)")}
OPT = {"ga": ("遗传算法", "a genetic algorithm"), "pso": ("粒子群算法", "particle swarm optimization"),
       "sa": ("模拟退火", "simulated annealing"), "grid": ("网格搜索", "grid search"),
       "bo": ("高斯过程贝叶斯优化（期望改进）", "Gaussian-process Bayesian optimization (expected improvement)"),
       "ga_gp": ("高斯过程代理辅助遗传算法", "a Gaussian-process-assisted genetic algorithm"),
       "pso_gp": ("高斯过程代理辅助粒子群", "Gaussian-process-assisted particle swarm optimization")}

# 智能解读里各小节的标题（中英两种界面都认）
SEC_CHECKS = {"判断依据", "Criteria"}
SEC_FINDINGS = {"主要发现", "Findings"}
SEC_CAUTIONS = {"注意事项", "Cautions"}
SEC_NEXT = {"下一步建议", "Next steps"}


def _s(v: Any, limit: int = MAX_LINE) -> str:
    s = "" if v is None else str(v)
    s = " ".join(s.split())
    return s[:limit]


def _pick(pair, lang):
    return pair[1] if lang == "en" else pair[0]


def _ds_name(req: Dict[str, Any]) -> str:
    ds = req.get("dataset")
    if not ds:
        return ""
    try:
        return STORE.get(ds).name
    except Exception:   # 数据集可能已被删除：只写不出名字，不报错
        return ""


def _q(name: str, lang: str) -> str:
    if not name:
        return ""
    return f"“{name}”" if lang == "zh" else f'"{name}"'


def _cols(v: Any, lang: str = "zh") -> str:
    if isinstance(v, list):
        return (", " if lang == "en" else "、").join(_s(x, 60) for x in v[:12])
    return _s(v, 60)


def _num(v: Any) -> Optional[str]:
    if isinstance(v, bool) or v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        return f"{v:g}"
    try:
        return f"{float(v):g}"
    except (TypeError, ValueError):
        return None


def method_sentence(api: str, req: Dict[str, Any], lang: str) -> str:
    """按接口和参数写一句方法描述。认不出的接口返回空字符串。"""
    if not isinstance(req, dict):
        req = {}
    en = lang == "en"
    ds = _q(_ds_name(req), lang)
    on = (f" on dataset {ds}" if ds else "") if en else (f"在数据集{ds}上，" if ds else "")
    col = _s(req.get("column"), 60)
    if api == "/api/stats/normality":
        return (f"The normality of {col or 'the data'}{on} was assessed with the Shapiro-Wilk and Anderson-Darling tests."
                if en else f"{on}采用 Shapiro-Wilk 检验和 Anderson-Darling 检验评价“{col}”的正态性。")
    if api == "/api/stats/capability":
        lsl, usl = _num(req.get("lsl")), _num(req.get("usl"))
        spec = (", " if en else "，").join(x for x in ((f"LSL = {lsl}" if lsl else ""), (f"USL = {usl}" if usl else "")) if x)
        tr = req.get("transform") == "boxcox"
        if en:
            return (f"Process capability of {col or 'the data'}{on} was evaluated with Cp and Cpk (within) and Pp and Ppk "
                    f"(overall){' using ' + spec if spec else ''}{', after a Box-Cox transformation' if tr else ''}.")
        return (f"{on}计算“{col}”的过程能力指数 Cp、Cpk（组内）和 Pp、Ppk（整体）"
                f"{'，规格限 ' + spec if spec else ''}{'，并先做 Box-Cox 变换' if tr else ''}。")
    if api == "/api/stats/test":
        t = TESTS.get(req.get("test"), ("假设检验", "a hypothesis test"))
        alt = {"greater": ("单侧（大于）", "one-sided (greater)"), "less": ("单侧（小于）", "one-sided (less)")}.get(
            req.get("alternative"), ("双侧", "two-sided"))
        if en:
            return f"A {alt[1]} {t[1]} was performed{' on ' + col if col else ''}{on}."
        return f"{on}对“{col}”做{alt[0]}{t[0]}。" if col else f"{on}做{alt[0]}{t[0]}。"
    if api == "/api/stats/chart":
        c = CHARTS.get(req.get("chart"), ("控制图", "a control chart"))
        r = RULES.get(str(req.get("rules", "we")), RULES["we"])
        p1 = _num(req.get("phase1"))
        if en:
            return (f"A {c[1]} of {col or 'the data'}{on} was constructed and evaluated with {r[1]}"
                    f"{'; limits were estimated from the first ' + p1 + ' points' if p1 else ''}.")
        return (f"{on}绘制“{col}”的{c[0]}，采用{r[0]}{'，控制限由前 ' + p1 + ' 个点（子组）估计' if p1 else ''}。")
    if api == "/api/stats/forecast":
        m = MODELS.get(req.get("model"), ("时间序列", "a time-series"))
        h = _num(req.get("h"))
        if en:
            return (f"{col or 'The series'}{on} was modelled with {m[1]}{', forecasting ' + h + ' steps ahead' if h else ''}; "
                    "the residuals were monitored with an individuals chart.")
        return (f"{on}用{m[0]}模型拟合“{col}”{'并向前预测 ' + h + ' 步' if h else ''}，再用单值控制图监控残差。")
    if api == "/api/optimize":
        ms = req.get("methods") or ["ga", "pso", "sa", "grid"]
        names = [_pick(OPT[m], lang) for m in ms if m in OPT]
        if req.get("problem") == "economic":
            return ("An economic design of the X̄ chart (sample size n, sampling interval h and limit width L) was "
                    f"optimized with {', '.join(names)}." if en else
                    f"用{'、'.join(names)}求 X̄ 控制图的经济设计（样本量 n、抽样间隔 h、控制限宽度 L）。")
        chart = "EWMA" if req.get("chart", "ewma") == "ewma" else "CUSUM"
        a0, d = _num(req.get("arl0")) or "370", _num(req.get("delta")) or "1"
        return (f"The {chart} chart parameters were optimized with {', '.join(names)} to minimize ARL₁ at a shift of "
                f"{d}σ subject to ARL₀ = {a0}." if en else
                f"在 ARL₀ = {a0} 的约束下，用{'、'.join(names)}优化 {chart} 控制图参数，使 {d}σ 偏移的 ARL₁ 最小。")
    if api == "/api/stats/t2":
        cols = _cols(req.get("columns"), lang)
        meth = "PCA (T² and SPE)" if req.get("method") == "pca" else "Hotelling T²"
        mz = "基于主成分分析的 T² 与 SPE 控制图" if req.get("method") == "pca" else "Hotelling T² 控制图"
        ref = _num(req.get("ref_rows")) if req.get("phase") == "phase2" else None
        if en:
            return (f"The variables {cols}{on} were monitored jointly with a {meth} chart"
                    f"{', using the first ' + ref + ' rows as reference data' if ref else ' (phase I)'}.")
        return (f"{on}对变量 {cols} 建立{mz}{'，前 ' + ref + ' 行作为参考数据（第二阶段监控）' if ref else '（第一阶段分析）'}。")
    if api == "/api/stats/gage":
        return (f"A crossed gauge R&R study (ANOVA method){on} was carried out on {col or 'the measurements'}."
                if en else f"{on}用方差分析法做交叉型量具 R&R 研究，测量值为“{col}”。")
    if api == "/api/stats/glm":
        fs = _cols(req.get("factors"), lang)
        return (f"A general linear model ANOVA{on} was fitted with response {col} and factors {fs}, followed by Tukey comparisons."
                if en else f"{on}以“{col}”为响应、{fs} 为因子做一般线性模型方差分析，并做 Tukey 多重比较。")
    if api == "/api/stats/alarm":
        cols = _cols(req.get("columns"), lang)
        ref = _num(req.get("ref_rows"))
        if en:
            return (f"Alarms on {cols}{on} were explained by comparing change-point models (step, drift, variance, outlier) "
                    f"by AIC, with MYT decomposition and similarity to past faults; the first {ref} rows were the in-control reference.")
        return (f"{on}对变量 {cols} 的报警做可解释分析：按 AIC 比较阶跃、漂移、方差变化和离群点等变点模型，"
                f"用 MYT 分解找带头变量，并与历史故障比对；前 {ref} 行为受控参考数据。")
    if api in ("/api/arl", "/api/path", "/api/compare"):
        names = _chart_names(req, en)
        a0 = _num(req.get("target_arl0"))
        if api == "/api/compare" and req.get("mode") == "labeled":
            return (f"The charts {', '.join(names)} were compared on the labelled data{on} by detection, delay and false-alarm rate."
                    if en else f"{on}在带故障标签的数据上比较 {'、'.join(names)} 的检出、延迟与误报。")
        if api == "/api/path":
            return (f"A single simulated series was used to illustrate when {', '.join(names)} first signal (one random run only)."
                    if en else f"用一条模拟序列演示 {'、'.join(names)} 的报警时刻（仅为一次随机实现）。")
        return (f"The charts {', '.join(names)} were calibrated by Monte Carlo simulation to a common in-control ARL₀"
                f"{' = ' + a0 if a0 else ''}, and their out-of-control ARL₁ was compared." if en else
                f"用蒙特卡洛模拟把 {'、'.join(names)} 校准到相同的在控 ARL₀{' = ' + a0 if a0 else ''}，再比较失控 ARL₁。")
    return ""


_BUILTIN_EN = {"shewhart": "Shewhart", "ewma": "EWMA", "cusum": "CUSUM"}
_BUILTIN_ZH = {"shewhart": "Shewhart 图", "ewma": "EWMA 图", "cusum": "CUSUM 图"}


def _chart_names(req: Dict[str, Any], en: bool) -> List[str]:
    """请求里各控制图在界面上的名字（如“EWMA（λ=0.1）”、自定义统计量用它自己的名字），不露 library 之类的内部类型名。"""
    from .api import parse_chart, parse_process
    from .phase1_api import _display
    try:
        process = parse_process(req.get("process") if isinstance(req.get("process"), dict) else {})
    except Exception:
        process = parse_process({})
    out: List[str] = []
    for c in req.get("charts") or []:
        if not isinstance(c, dict):
            continue
        name = None
        try:
            spec = parse_chart(c, process)
            if en and spec.type in _BUILTIN_EN and not spec.name:
                name = {"ewma": f"EWMA (λ={spec.lam:g})", "cusum": f"CUSUM (k={spec.k:g})"}.get(spec.type, "Shewhart")
                if spec.residual:
                    name = "residual " + name
            else:
                name = _display(spec, en=en)
        except Exception:   # 方法已经不在（例如插件被删）：用请求里能认出的名字，认不出就说“控制图库方法”
            t = c.get("type")
            name = c.get("name") or (_BUILTIN_EN if en else _BUILTIN_ZH).get(t) or (
                "a chart-library method" if en else "控制图库方法")
        out.append(_s(name, 60))
    return out


def _sections(ins: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {"checks": [], "findings": [], "cautions": [], "next": []}
    for sec in ins.get("sections") or []:
        if not isinstance(sec, dict):
            continue
        t = _s(sec.get("title"), 40)
        key = ("checks" if t in SEC_CHECKS else "findings" if t in SEC_FINDINGS else
               "cautions" if t in SEC_CAUTIONS else "next" if t in SEC_NEXT else None)
        if key is None:
            continue
        for it in sec.get("items") or []:
            if isinstance(it, dict) and _s(it.get("text")):
                out[key].append({"ok": it.get("ok"), "text": _s(it.get("text"))})
            elif isinstance(it, str) and _s(it):
                out[key].append({"ok": None, "text": _s(it)})
    return out


def _end(s: str, lang: str) -> str:
    s = s.rstrip()
    if not s:
        return s
    if s[-1] in "。.!?！？；;":
        return s
    return s + ("." if lang == "en" else "。")


def build_draft(items: Any, lang: str = "zh") -> Dict[str, Any]:
    if not isinstance(items, list) or not items:
        raise InputError("报告里还没有内容：先在各页结果上方点“加入报告”")
    if len(items) > MAX_ITEMS:
        raise InputError(f"报告最多 {MAX_ITEMS} 项")
    en = lang == "en"
    methods: List[str] = []
    results: List[str] = []
    cautions: List[str] = []
    nexts: List[str] = []
    seen = set()

    def add_once(lst, text, limit):
        k = text.strip()
        if k and k not in seen and len(lst) < limit:
            seen.add(k)
            lst.append(k)

    n = 0
    for it in items:
        if not isinstance(it, dict):
            continue
        n += 1
        title = _s(it.get("page") or it.get("title"), 80)
        cfg = it.get("config") if isinstance(it.get("config"), dict) else {}
        m = method_sentence(_s(cfg.get("api"), 60), cfg.get("request") or {}, lang)
        if m:
            methods.append(f"({n}) {m}" if en else f"（{n}）{m}")
        ins = next((b for b in (it.get("blocks") or []) if isinstance(b, dict) and b.get("type") == "insight"), None)
        note = _s(it.get("note"))
        if ins is None:
            line = f"({n}) {title}" if en else f"（{n}）{title}"
            results.append(_end(line + (f": {note}" if en and note else f"：{note}" if note else ""), lang))
            continue
        secs = _sections(ins)
        head = _s(ins.get("headline"))
        finds = [f["text"] for f in secs["findings"][:3]]
        if en:
            line = f"({n}) {title}: {_end(head, lang)}" + (" " + " ".join(_end(f, lang) for f in finds) if finds else "")
        else:
            line = f"（{n}）{title}：{_end(head, lang)}" + ("".join(_end(f, lang) for f in finds) if finds else "")
        if note:
            line += (" " if en else "") + _end(note, lang)
        results.append(line)
        for c in secs["checks"]:
            if c["ok"] is False:
                add_once(cautions, (f"{title}: not met: " if en else f"{title}：未满足——") + c["text"], 12)
        for c in secs["cautions"][:3]:
            add_once(cautions, (f"{title}: " if en else f"{title}：") + c["text"], 12)
        for c in secs["next"][:2]:
            add_once(nexts, c["text"], 6)
    if not n:
        raise InputError("报告里还没有内容：先在各页结果上方点“加入报告”")
    if en:
        intro = (f"This report contains {n} analysis item{'s' if n > 1 else ''}, all computed with the SPC Research Console.")
        disc_intro = "The following points should be kept in mind when interpreting these results:"
        next_intro = "Possible further work:"
        titles = ("Methods", "Results", "Discussion and cautions")
        none_c = "The rule-based interpretations raised no specific cautions."
    else:
        intro = f"本报告共包含 {n} 项分析，均由 SPC 科研控制台计算。"
        disc_intro = "解读这些结果时需要注意："
        next_intro = "后续可以做的工作："
        titles = ("方法", "结果", "讨论与注意事项")
        none_c = "各项的规则解读没有提出特别的注意事项。"
    meth_text = " ".join([intro] + methods) if en else intro + "".join(methods)
    disc_lines = [disc_intro] + [f"- {_end(c, lang)}" for c in cautions] if cautions else [none_c]
    if nexts:
        disc_lines += [next_intro] + [f"- {_end(x, lang)}" for x in nexts]
    sections = [{"title": titles[0], "text": meth_text},
                {"title": titles[1], "text": "\n".join(results)},
                {"title": titles[2], "text": "\n".join(disc_lines)}]
    text = "\n\n".join(f"{s['title']}\n{s['text']}" for s in sections)
    return {"sections": sections, "text": text, "n_items": n, "lang": lang}


def draft_api(req: Dict[str, Any]) -> Dict[str, Any]:
    lang = "en" if req.get("lang") == "en" else "zh"
    return build_draft(req.get("items"), lang)
