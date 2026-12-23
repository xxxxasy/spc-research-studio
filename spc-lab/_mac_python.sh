# 供 .command 脚本共用：找到合适的 Python，结果放在数组 PY 里。
# 用法：source "_mac_python.sh"（需要先 cd 到 spc-lab 目录，并已定义 say 与 pause 函数）

# 1. 优先使用 conda 的 research 环境（spc-lab/README.md 推荐的环境）
CONDA=""
for c in "$(command -v conda 2>/dev/null)" \
         "$HOME/miniforge3/bin/conda" "$HOME/miniconda3/bin/conda" "$HOME/anaconda3/bin/conda" \
         "/opt/homebrew/Caskroom/miniforge/base/bin/conda" "/opt/miniconda3/bin/conda" "/opt/anaconda3/bin/conda"; do
  if [ -n "$c" ] && [ -x "$c" ]; then CONDA="$c"; break; fi
done

# SPC_DEPS=console 时只装控制台需要的 numpy（更快）；默认装全部依赖（自检和研究闭环需要）
if [ "${SPC_DEPS:-full}" = "console" ]; then
  DEPS_IMPORT='import numpy'
  DEPS_PIP=("numpy>=1.26")
  DEPS_NAME="numpy"
else
  DEPS_IMPORT='import numpy, scipy, anthropic, openai'
  DEPS_PIP=("numpy>=1.26" "scipy>=1.11" "anthropic>=1,<2" "openai>=1")
  DEPS_NAME="numpy、scipy、anthropic、openai"
fi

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
    say "首次运行：在 spc-lab/.venv 创建独立的 Python 环境（用 ${BASE}）"
    "$BASE" -m venv .venv || { echo "创建环境失败"; pause; exit 1; }
  fi
  PY=(.venv/bin/python)
  if ! "${PY[@]}" -c "$DEPS_IMPORT" 2>/dev/null; then
    say "安装依赖（${DEPS_NAME}），首次需要几分钟"
    "${PY[@]}" -m pip install --upgrade pip >/dev/null
    "${PY[@]}" -m pip install "${DEPS_PIP[@]}" \
      || { echo "依赖安装失败，请检查网络后重试"; pause; exit 1; }
  fi
fi

