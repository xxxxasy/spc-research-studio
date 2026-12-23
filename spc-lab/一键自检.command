#!/bin/bash
# SPC Lab 一键自检（Mac 双击运行）
# 做三件事：找到合适的 Python → 准备依赖 → 运行全部测试，并用中文告诉你结果。
# 不需要懂终端。第一次运行如果 macOS 提示"无法验证开发者"，请在访达里右键本文件 → 打开。
cd -- "$(dirname -- "$0")" || exit 1

pause() { echo; read -r -p "按回车键关闭此窗口……" _; }
say() { echo; echo "==> $*"; }

source ./_mac_python.sh

say "Python 版本：$("${PY[@]}" -c 'import sys; print(sys.version.split()[0])')"
say "运行全部测试（引擎对照 R spc 基准、模型路由、沙箱、编排器离线空跑）"
if "${PY[@]}" -m unittest discover -s tests; then
  say "自检通过：实验引擎和研究闭环在这台电脑上可以正常运行。"
  echo "下一步可以试跑离线研究闭环（不调用任何模型、不花钱），见 spc-lab/README.md 的『研究闭环编排器』一节。"
else
  say "有测试没有通过。请把上面窗口里的内容复制给 Claude，它可以帮你看原因。"
fi
pause
