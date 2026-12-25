"""把本机算出的机器学习图关键输出与黄金值（tests/golden_ml_repro.json）逐项对照，打印每项的相对差别。
GitHub Actions 在每个平台上运行它，日志里就能看到各平台和黄金值差多少；最后一行 REPRO_JSON 是机器可读的汇总。
只打印，不判定通过与否（判定在 tests/test_rc_iforest_repro.py）。"""
import json
import os
import platform
import sys
import tempfile

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("SPC_LAB_HOME", tempfile.mkdtemp(prefix="spc-repro-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np  # noqa: E402

import ml_repro_cases as C  # noqa: E402


def main():
    g = C.load_golden()
    o = C.compute_all()
    rep = {"platform": platform.platform(), "machine": platform.machine(), "python": platform.python_version(),
           "numpy": np.__version__, "fits": {}, "labeled": {}}
    print(rep["platform"], rep["machine"], "python", rep["python"], "numpy", rep["numpy"])
    for name, a in o["fits"].items():
        b = g["fits"][name]
        vals = [a[k] for k in ("scores_sum", "train_q99", "z0", "h_hi")] + a["scores_rows"]
        ref = [b[k] for k in ("scores_sum", "train_q99", "z0", "h_hi")] + b["scores_rows"]
        same = all(x == y for x, y in zip(vals, ref))
        worst = max(C.rel(x, y) for x, y in zip(vals, ref))
        rep["fits"][name] = {"bitwise_same": same, "max_rel_diff": worst}
        print(f"{name:26s} 逐位相同 {str(same):5s} 最大相对差 {worst:.3e}")
    for name, a in o["labeled"].items():
        b = g["labeled"][name]
        r = {"alarms_same": a["alarms"] == b["alarms"],
             **{k: [a[k], b[k]] for k in ("false_alarms", "segments_detected", "median_delay")},
             "h_rel": C.rel(a["h"], b["h"]), "arl_rel": C.rel(a["calibration_arl0"], b["calibration_arl0"])}
        rep["labeled"][name] = r
        print(f"多图对比 {name:26s} 报警位置相同 {r['alarms_same']}  误报 {a['false_alarms']}/{b['false_alarms']}  "
              f"控制限相对差 {r['h_rel']:.3e}  ARL 相对差 {r['arl_rel']:.3e}")
    rep["feat"] = {}
    for case, rows in o.get("feat", {}).items():
        for name, a in rows.items():
            b = g.get("feat", {}).get(case, {}).get(name)
            if b is None:
                continue
            r = {"alarms_same": a["alarms"] == b["alarms"], "false_alarms": [a["false_alarms"], b["false_alarms"]],
                 "h_rel": C.rel(a["h"], b["h"])}
            rep["feat"][f"{case}/{name}"] = r
            print(f"新功能 {case:18s} {name:24s} 报警位置相同 {r['alarms_same']}  误报 {a['false_alarms']}/{b['false_alarms']}  "
                  f"控制限相对差 {r['h_rel']:.3e}")
    print("REPRO_JSON " + json.dumps(rep, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
