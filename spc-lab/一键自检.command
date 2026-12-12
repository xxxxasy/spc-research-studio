#!/bin/bash
# SPC Lab 一键自检（Mac 双击运行）
# 做三件事：找到合适的 Python → 准备依赖 → 运行全部测试，并用中文告诉你结果。
# 不需要懂终端。第一次运行如果 macOS 提示"无法验证开发者"，请在访达里右键本文件 → 打开。
cd -- "$(dirname -- "$0")" || exit 1

pause() { echo; read -r -p "按回车键关闭此窗口……" _; }
say() { echo; echo "==> $*"; }

# 1. 优先使用 conda 的 research 环境（spc-lab/README.md 推荐的环境）
CONDA=""
for c in "$(command -v conda 2>/dev/null)" \
         "$HOME/miniforge3/bin/conda" "$HOME/miniconda3/bin/conda" "$HOME/anaconda3/bin/conda" \
         "/opt/homebrew/Caskroom/miniforge/base/bin/conda" "/opt/miniconda3/bin/conda" "/opt/anaconda3/bin/conda"; do
  if [ -n "$c" ] && [ -x "$c" ]; then CONDA="$c"; break; fi
done

PY=()
if [ -n "$CONDA" ] && "$CONDA" env list 2>/dev/null | awk '{print $1}' | grep -qx research; then
  say "使用 conda 的 research 环境"
  PY=("$CONDA" run --no-capture-output -n research python)
else
  # 2. 否则找一个 3.10 以上的 Python，在 spc-lab/.venv 里建独立环境（不影响系统）
  for p in python3.13 python3.12 python3.11 python3.10 \
           /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
    if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
      BASE="$p"; break
    fi
  done
  if [ -z "${BASE:-}" ]; then
    say "没有找到 Python 3.10 或更新的版本"
    echo "Mac 自带的 python3 通常是 3.9，版本不够。请任选一种方式安装后再双击本文件："
    echo "  · 从 https://www.python.org/downloads/macos/ 下载安装 Python 3.12"
    echo "  · 或安装 Miniforge，并创建 research 环境（见 spc-lab/README.md）"
    pause; exit 1
  fi
  if [ ! -x .venv/bin/python ]; then
    say "首次运行：在 spc-lab/.venv 创建独立的 Python 环境（用 $BASE）"
    "$BASE" -m venv .venv || { echo "创建环境失败"; pause; exit 1; }
  fi
  PY=(.venv/bin/python)
  if ! "${PY[@]}" -c 'import numpy, scipy, anthropic, openai' 2>/dev/null; then
    say "安装依赖（numpy、scipy、anthropic、openai），首次需要几分钟"
    "${PY[@]}" -m pip install --upgrade pip >/dev/null
    "${PY[@]}" -m pip install "numpy>=1.26" "scipy>=1.11" "anthropic>=1,<2" "openai>=1" \
      || { echo "依赖安装失败，请检查网络后重试"; pause; exit 1; }
  fi
fi

say "Python 版本：$("${PY[@]}" -c 'import sys; print(sys.version.split()[0])')"
say "运行全部测试（引擎对照 R spc 基准、模型路由、沙箱、编排器离线空跑）"
if "${PY[@]}" -m unittest discover -s tests; then
  say "自检通过：实验引擎和研究闭环在这台电脑上可以正常运行。"
  echo "下一步可以试跑离线研究闭环（不调用任何模型、不花钱），见 spc-lab/README.md 的『研究闭环编排器』一节。"
else
  say "有测试没有通过。请把上面窗口里的内容复制给 Claude，它可以帮你看原因。"
fi
pause
