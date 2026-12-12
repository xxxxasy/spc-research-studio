"""命令行：

  python -m spc_lab.orchestrator init 课题.json --run-id pilot1 [--mock | --llm-config config/models.json]
  python -m spc_lab.orchestrator status pilot1
  python -m spc_lab.orchestrator step pilot1          # 一直执行到下一个人工审核点或结束
  python -m spc_lab.orchestrator approve pilot1 H1 --by 姓名 --select I1,I3 --note "意见"
  python -m spc_lab.orchestrator revise  pilot1 H1 --by 姓名 --note "请多考虑……"
  python -m spc_lab.orchestrator reject  pilot1 H2 --by 姓名 --note "理由"
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .core import OrchestratorError, Run

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "runs"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m spc_lab.orchestrator")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init")
    p.add_argument("topic", type=Path)
    p.add_argument("--run-id", required=True)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--mock", action="store_true", help="离线模拟模型，不调用真实 API")
    g.add_argument("--llm-config", help="模型配置文件，例如 config/models.json")
    for name in ("status", "step"):
        sub.add_parser(name).add_argument("run_id")
    for name in ("approve", "revise", "reject"):
        q = sub.add_parser(name)
        q.add_argument("run_id")
        q.add_argument("gate")
        q.add_argument("--by", required=True)
        q.add_argument("--note", default="")
        if name == "approve":
            q.add_argument("--select", help="H1：逗号分隔的想法编号")
    a = ap.parse_args(argv)

    try:
        if a.cmd == "init":
            run = Run.init(a.topic, RUNS, a.run_id, a.llm_config, mock=a.mock)
        else:
            run = Run(RUNS / a.run_id)
            if a.cmd == "step":
                run.step(progress=lambda m: print(m, file=sys.stderr))
            elif a.cmd == "approve":
                sel = [s.strip() for s in a.select.split(",")] if a.select else None
                run.approve(a.gate, a.by, a.note, sel)
            elif a.cmd == "revise":
                run.revise(a.gate, a.by, a.note)
            elif a.cmd == "reject":
                run.reject(a.gate, a.by, a.note)
    except OrchestratorError as e:
        print("错误：", e, file=sys.stderr)
        return 2

    st = run.state
    print(f"运行 {st['run_id']}：阶段 {st['stage']}，状态 {st['status']}"
          + (f"，待审核 {st['pending_gate']}（见 {run.dir / 'review' / (st['pending_gate'] + '.md')}）"
             if st.get("pending_gate") else ""))
    if st["status"] == "done":
        print(f"结果见 {run.dir / 'review' / 'S5.md'}")
    for i in st["ideas"]:
        print(f"  {i['id']} [{i['status']}] {i.get('title')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
