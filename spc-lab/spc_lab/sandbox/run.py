"""在隔离子进程中执行引擎任务。由编排器调用：

    python -I run.py 任务.json 输出.json

任务类型
- experiment: {"task": "experiment", "config": spc-lab-experiment/1}
- compare:    {"task": "compare", ...strict_superiority 的参数}
插件文件在加载前再做一次静态检查。
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))  # -I 模式不含脚本目录，手动加入项目根

from spc_lab.engine.charts import ChartSpec  # noqa: E402
from spc_lab.engine.compare import strict_superiority  # noqa: E402
from spc_lab.engine.experiment import run_experiment  # noqa: E402
from spc_lab.engine.process import ProcessSpec  # noqa: E402
from spc_lab.sandbox.check import check_plugin_source  # noqa: E402


def _check_plugins(chart_dicts):
    for c in chart_dicts:
        if c.get("type") == "plugin":
            errs = check_plugin_source(Path(c["plugin_path"]).read_text(encoding="utf-8"))
            if errs:
                raise ValueError("插件静态检查未通过：" + "；".join(errs))


def main(task_path: str, out_path: str) -> int:
    task = json.loads(Path(task_path).read_text(encoding="utf-8"))
    try:
        if task["task"] == "experiment":
            _check_plugins(task["config"]["charts"])
            out = run_experiment(task["config"])
        elif task["task"] == "compare":
            _check_plugins([task["new_spec"], *task["baselines"].values()])
            out = strict_superiority(
                [ProcessSpec.from_dict(p) for p in task["process_grid"]], task["new_name"],
                ChartSpec.from_dict(task["new_spec"]),
                {k: ChartSpec.from_dict(v) for k, v in task["baselines"].items()},
                task["h_by_process"], task["ic_status_new"], task["deltas"], task["focus"],
                int(task["n"]), int(task["horizon"]), int(task["seed"]),
                float(task.get("margin", 0.0)), float(task.get("worse_threshold", 0.10)))
        else:
            raise ValueError(f"未知任务 {task['task']}")
        res = {"ok": True, "result": out}
    except Exception as e:  # 失败信息返回给编排器与工程智能体
        res = {"ok": False, "error": f"{type(e).__name__}: {e}", "traceback": traceback.format_exc()[-3000:]}
    Path(out_path).write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
