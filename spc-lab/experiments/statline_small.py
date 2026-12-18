"""统计线小规模实验：在控制台引擎里跑，和 T²、MEWMA、MCUSUM 比较。

统一规则（统计线 config.py）：p = 10，ARL₀ = 200，每次重复先抽 m = 500 个在控观测估计参数（第一阶段），
各方法都用代入法控制限（参数已知时校准到 ARL₀ = 200，再代入估计值）；τ = 0 的零态 ARL 记为 ARL₁。
在控过程取 N(0, I)（统计线标准化后的在控模型）。

尺度换算（统计线 → 控制台）：
  均值：统计线在子集 S 的每个变量上加 d；控制台的 δ 是马氏距离，所以 δ = d·√|S|。
  方差：统计线的方差比 r；控制台 variance_scale 的 δ = r − 1。
  相关：统计线把一对变量的相关改成 ρ；控制台 corr_change，vars = 这一对，corr_new = ρ。

CED（统计线 config：CED_TAUS = 10, 20, 50；CED_SHIFTS）：前 τ 个观测在控，CED = E[T − τ | T > τ]。

用法：python3 experiments/statline_small.py smoke|small|ced  [输出 JSON 路径]
"""
import json
import math
import sys
import time

from spc_lab.engine import estimated
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.process import ProcessSpec

P, ARL0, M = 10, 200.0, 500
LIMITS = "aarl"   # 各方法都把控制限调整到 AARL₀ = 200（第一阶段估计误差算在内），在控水平才一致
CHARTS = [("本方法", ChartSpec(type="library", method="bayes_struct", params={})),
          ("MEWMA", ChartSpec(type="library", method="mewma", params={"lam": 0.1})),
          ("MCUSUM", ChartSpec(type="library", method="mcusum", params={"k": 0.5})),
          ("T²", ChartSpec(type="library", method="hotelling_t2", params={}))]
MEAN_SHIFTS = [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 3.0]
VAR_RATIOS = [1.25, 1.5, 1.75, 2.0, 2.5, 3.0, 4.0]
CORR_VALUES = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
SUBSETS = {"x1": [0], "x3,x7": [2, 6]}
CED_TAUS = [10, 20, 50]
CED_SHIFTS = {"mean": [0.5, 1.0, 2.0], "var": [1.5, 2.0, 3.0], "corr": [0.4, 0.6, 0.8]}


def run(scale: str):
    taus = [0]
    if scale == "smoke":
        plan = [("mean", "x1", [0.5, 1.0, 2.0])]
        st_extra = {"reps": 100, "inner": 40, "ml_reps": 20}
    elif scale == "ced":
        plan = [("mean", s, CED_SHIFTS["mean"]) for s in SUBSETS] + [("var", s, CED_SHIFTS["var"]) for s in SUBSETS] + \
               [("corr", "x3-x7", [r]) for r in CED_SHIFTS["corr"]]
        st_extra = {"reps": 100, "inner": 40, "ml_reps": 20}
        taus = CED_TAUS
    else:
        plan = [("mean", s, MEAN_SHIFTS) for s in SUBSETS] + [("var", s, VAR_RATIOS) for s in SUBSETS] + \
               [("corr", "x3-x7", [r]) for r in CORR_VALUES]
        st_extra = {"reps": 200, "inner": 40, "ml_reps": 30}
    proc = ProcessSpec(dim=P, corr=0.0)
    st = estimated.parse_settings({"m": M, "n": 1, "sigma_est": "mr", "limits": LIMITS}, P)
    st.update(st_extra)
    rows, ic = [], {}
    t0 = time.time()
    for tau in taus:
      for kind, sub, sizes in plan:
          vars_ = [2, 6] if kind == "corr" else SUBSETS[sub]
          if kind == "mean":
              ftype, deltas, extra = "mean_shift", [d * math.sqrt(len(vars_)) for d in sizes], {"vars": tuple(vars_)}
          elif kind == "var":
              ftype, deltas, extra = "variance_scale", [r - 1.0 for r in sizes], {"vars": tuple(vars_)}
          else:
              ftype, deltas, extra = "corr_change", [1.0], {"vars": tuple(vars_), "corr_new": sizes[0]}
          out = estimated.evaluate(proc, [c for _, c in CHARTS], deltas, ARL0, st, seed=20261218, precision="fast",
                                   fault_type=ftype, fault_extra=extra, labels=[n for n, _ in CHARTS], tau=tau)
          for f in out["failed"]:
              print("FAILED", f, flush=True)
          for r in out["results"]:
              ic.setdefault(r["name"], {"h": r["h"], "aarl0": r["ic"]["aarl"], "aarl0_se": r["ic"]["aarl_se"],
                                        "reps": r["ic"]["n_reps"]})
              for size, o in zip(sizes, r["oc"]):
                  rows.append({"type": kind, "subset": sub, "size": size, "method": r["name"], "tau": tau,
                               "arl1": o["aarl"], "se": o["aarl_se"], "sdarl": o["sdarl"]})
          print(f"tau={tau} {kind} {sub} done, {time.time() - t0:.0f}s", flush=True)
    return {"scale": scale, "p": P, "arl0": ARL0, "phase1_m": M, "settings": st, "in_control": ic, "rows": rows,
            "seconds": round(time.time() - t0, 1)}


if __name__ == "__main__":
    scale = sys.argv[1] if len(sys.argv) > 1 else "smoke"
    res = run(scale)
    if len(sys.argv) > 2:
        with open(sys.argv[2], "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1, default=float)
    print(json.dumps(res["in_control"], ensure_ascii=False, default=float))
    for r in res["rows"]:
        print(f'tau={r["tau"]:2d} {r["type"]:5s} {r["subset"]:6s} {r["size"]:5g} {r["method"]:7s} {r["arl1"]:8.2f} ±{r["se"]:.2f}')
