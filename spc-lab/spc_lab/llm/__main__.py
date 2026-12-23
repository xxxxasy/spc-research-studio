"""模型配置自检：

  python -m spc_lab.llm config/models.local.json          # 只看路由表与配置问题
  python -m spc_lab.llm config/models.local.json --ping   # 给每个模型发一条极短请求，检查连通与 JSON 输出
"""
from __future__ import annotations

import argparse
import json
import time

from .agents_check import ping_alias
from .router import LLMRouter


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m spc_lab.llm")
    ap.add_argument("config")
    ap.add_argument("--ping", action="store_true")
    a = ap.parse_args(argv)
    r = LLMRouter.from_file(a.config)
    print("费用：", "本地模型，不产生费用" if r.is_local_only() else "包含云端模型，会产生费用")
    bad = r.same_model_violations()
    for b in bad:
        print("写审分离冲突：", b)
    used = sorted({a for role in r.roles for a in r.candidates(role)})
    for alias in used:
        spec = r.models[alias]
        try:
            mid = spec.resolve_model()
        except Exception as e:
            print(f"[{alias}] 未就绪：{e}")
            continue
        line = f"[{alias}] 厂商 {spec.provider}（家族 {r.family_of(alias)}）模型 {mid}"
        if a.ping:
            t0 = time.time()
            ok, msg = ping_alias(r, alias)
            line += f" → {'通过' if ok else '失败'}（{time.time() - t0:.1f}s）{msg}"
        print(line)
    print("角色分工：", json.dumps({k: [x["alias"] for x in v] for k, v in r.describe().items()}, ensure_ascii=False))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
