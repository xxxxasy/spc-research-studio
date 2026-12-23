"""命令行：python -m spc_lab.engine run 实验.json -o 结果.json [--runs 记录.json --plan-id ID --plan-version N]

--runs 另存 spc-runs/1 逐次运行记录，可在控制台“研究笔记本”的研究方案里导入审计（旧参数名 --workbench 仍可用）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .experiment import run_experiment, to_runs_import


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m spc_lab.engine", description="SPC Lab 实验引擎")
    sub = ap.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="运行一个实验配置")
    run.add_argument("config", type=Path)
    run.add_argument("-o", "--output", type=Path, required=True, help="结果 JSON 路径")
    run.add_argument("--runs", "--workbench", dest="runs", type=Path, help="另存 spc-runs/1 逐次运行记录（研究笔记本可导入）")
    run.add_argument("--plan-id", help="研究方案编号（与 --runs 一起使用）")
    run.add_argument("--plan-version", type=int, help="研究方案版本号")
    args = ap.parse_args(argv)

    cfg = json.loads(args.config.read_text(encoding="utf-8"))
    want_runs = args.runs is not None
    if want_runs and (not args.plan_id or args.plan_version is None):
        ap.error("--runs 需要同时提供 --plan-id 与 --plan-version")
    res = run_experiment(cfg, export_runs=want_runs, progress=lambda m: print("·", m, file=sys.stderr))

    export_error = None
    if want_runs:
        try:
            args.runs.write_text(json.dumps(to_runs_import(res, args.plan_id, args.plan_version),
                                                 ensure_ascii=False), encoding="utf-8")
        except ValueError as e:
            export_error = f"{e}（本次共 {len(res['runs'])} 条）"
        res = {k: v for k, v in res.items() if k != "runs"}
    args.output.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"协议哈希 {res['protocol_hash'][:16]}…  用时 {res['seconds']}s")
    for r in res["results"]:
        ic = r["ic_validation"]
        print(f"{r['name']:<28} h={r['h']:.4f}  ARL0={ic['restricted_mean']:.1f}±{ic['mcse']:.1f}  [{ic['status']}]")
        for o in r["oc"]:
            val = o.get("restricted_ced") if o["tau"] and o["tau"] > 1 else o["restricted_mean"]
            tag = "CED" if o["tau"] and o["tau"] > 1 else "ARL1"
            print(f"    {o['scenario']:<44} {tag}={val:.2f}")
    for w in res["warnings"]:
        print("警告:", w)
    if export_error:
        print("未生成逐次运行记录文件:", export_error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
