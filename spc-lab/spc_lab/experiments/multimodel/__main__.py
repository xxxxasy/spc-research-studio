"""命令行：python3 -m spc_lab.experiments.multimodel <命令> [选项]

  prepare-data   下载并校验 7 份公开数据，转成 CSV（只需一次）
  run            运行对比；--dry-run 只打印计划和估算（不发任何请求），--mock 用假的 AI 服务（不联网、不花钱）
  summarize      根据 results.csv 重新生成汇总表

例子：
  python3 -m spc_lab.experiments.multimodel prepare-data
  python3 -m spc_lab.experiments.multimodel run --dry-run
  python3 -m spc_lab.experiments.multimodel run --mock --results /tmp/mm-mock
  python3 -m spc_lab.experiments.multimodel run                       # 付费运行（会先让你输入 yes 确认）
  python3 -m spc_lab.experiments.multimodel run --models claude-small --tasks T01,T07 --reps 1 --max-calls 10
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _list(v):
    return [x.strip() for x in v.split(",") if x.strip()] if v else None


def main(argv=None) -> int:
    from . import data, runner
    ap = argparse.ArgumentParser(prog="python3 -m spc_lab.experiments.multimodel",
                                 description="SPC 控制台多模型对比（A 仅对话 / B 平台 / C 平台 + 技能）",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--results", type=Path, default=None,
                       help=f"结果文件夹（默认 {runner.DEFAULT_RESULTS}，不在仓库里）")
        p.add_argument("--data-dir", type=Path, default=None, help="数据 CSV 所在文件夹（默认 结果文件夹/data）")

    p = sub.add_parser("prepare-data", help="下载并校验公开数据")
    common(p)
    p = sub.add_parser("run", help="运行对比")
    common(p)
    p.add_argument("--models", help="逗号分隔的模型名（models.json 里的名字），默认 " + ",".join(runner.load_models()["default_models"]))
    p.add_argument("--arms", default="A,B", help="A 仅对话、B 平台、C 平台 + 技能（默认 A,B；C 默认不跑）")
    p.add_argument("--with-skills", action="store_true", help="加上 C 臂（等于 --arms A,B,C）")
    p.add_argument("--reps", type=int, default=3, help="每题每臂重复几次（默认 3）")
    p.add_argument("--tasks", help="只跑这些题号，逗号分隔，例如 T01,T07")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="只打印计划和花费估算，不发任何请求")
    mode.add_argument("--mock", action="store_true", help="用假的 AI 服务走一遍全流程（不联网、不需要密钥、不花钱）")
    p.add_argument("--budget-anthropic", type=float, default=None, help="Claude 的预算上限（美元，默认见 models.json）")
    p.add_argument("--budget-deepseek", type=float, default=None, help="DeepSeek 的预算上限（美元，默认见 models.json）")
    p.add_argument("--max-calls", type=int, default=None, help="这次运行最多发多少次 API 请求（试跑用）")
    p.add_argument("--max-retries", type=int, default=2, help="网络等原因失败的作答最多重试几次（默认 2）")
    p.add_argument("--a-data", choices=["csv", "name"], default="csv",
                   help="A 臂里怎么给数据：csv 把数据以文字附在题目后（默认），name 只给数据名称")
    p.add_argument("--home", type=Path, default=None,
                   help="控制台数据目录（默认和控制台相同，即 ~/.spc-lab，这样能用你在控制台保存的密钥；--mock 时默认用临时目录）")
    p.add_argument("--yes", action="store_true", help="付费运行时不再询问确认")
    p = sub.add_parser("summarize", help="重新生成汇总表")
    common(p)
    a = ap.parse_args(argv)

    if a.cmd == "prepare-data":
        res = Path(a.results or runner.DEFAULT_RESULTS)
        d = Path(a.data_dir or res / "data")
        print(f"把数据放到 {d}")
        try:
            data.prepare(d)
        except Exception as e:   # noqa: BLE001
            print(f"准备数据失败：{e}")
            return 1
        print("数据准备好了。")
        return 0

    if a.cmd == "summarize":
        import json
        res = Path(a.results or runner.DEFAULT_RESULTS)
        try:   # 用最近一次运行的设置（模型、臂、次数、题目）算“计划多少次”
            last = json.loads((res / "state.json").read_text(encoding="utf-8"))["runs"][-1]
            kw = {"models": list(last["models"]), "arms": last["arms"], "reps": last["reps"], "tasks": last["tasks"]}
        except (OSError, ValueError, KeyError, IndexError):
            kw = {}
        r = runner.Runner(results_dir=res, data_dir=a.data_dir, mode="mock", **kw)
        r.write_summary()
        print(f"已更新 {r.results_dir / 'summary.md'}")
        return 0

    arms = _list(a.arms) or ["A", "B"]
    if a.with_skills and "C" not in arms:
        arms.append("C")
    budgets = {}
    if a.budget_anthropic is not None:
        budgets["anthropic"] = a.budget_anthropic
    if a.budget_deepseek is not None:
        budgets["deepseek"] = a.budget_deepseek
    r = runner.Runner(models=_list(a.models), arms=arms, reps=a.reps, tasks=_list(a.tasks), results_dir=a.results,
                      data_dir=a.data_dir, mode="mock" if a.mock else "real", budgets=budgets, max_calls=a.max_calls,
                      a_data=a.a_data, max_retries=a.max_retries, home=a.home)
    if a.dry_run:
        print("（试算：不发任何请求，不需要密钥）\n")
        r.print_plan()
        return 0

    def confirm(msg):
        if a.yes:
            return True
        try:
            return input(msg).strip().lower() == "yes"
        except EOFError:
            return False
    return r.run(confirm=confirm)


if __name__ == "__main__":
    sys.exit(main())
