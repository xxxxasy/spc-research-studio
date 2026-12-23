#!/bin/bash
# “SPC 科研控制台.app”里真正运行的启动脚本（build_mac_app.sh 把它复制到 .app/Contents/MacOS/spc-console）。
# 做三件事：找到仓库文件夹 → 找到装好 numpy 的 Python（优先安装程序建的 spc-lab/.venv）→ 运行 desktop/app.py。
# 只用 macOS 自带的 bash 3.2 语法。出错时弹对话框，详情写在 ~/.spc-lab/desktop.log。

HOME_DIR="${SPC_LAB_HOME:-$HOME/.spc-lab}"
mkdir -p "$HOME_DIR" 2>/dev/null
LOG="$HOME_DIR/desktop.log"
# 从访达打开的程序拿到的 PATH 很短，补上常见的 Python 安装位置
export PATH="/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/Current/bin:$PATH"

alert() {
  echo "$(date '+%Y-%m-%d %H:%M:%S') 启动脚本：$1" >>"$LOG"
  /usr/bin/osascript - "$1" >/dev/null 2>&1 <<'EOF'
on run argv
  display dialog (item 1 of argv) with title "SPC 科研控制台" buttons {"好"} default button 1 with icon caution
end run
EOF
}

HERE="$(cd "$(dirname "$0")" && pwd)"
BUNDLE="$(cd "$HERE/../.." && pwd)"
BUNDLE_PARENT="$(dirname "$BUNDLE")"

is_repo() { [ -n "$1" ] && [ -f "$1/desktop/app.py" ] && [ -f "$1/spc-lab/spc_lab/studio/server.py" ]; }

# 1. 仓库位置：环境变量 → 制作时记下的路径 → .app 还放在仓库的 desktop/dist 里时按相对位置找
REPO=""
for c in "${SPC_LAB_REPO:-}" \
         "$(cat "$BUNDLE/Contents/Resources/repo_path.txt" 2>/dev/null)" \
         "$BUNDLE_PARENT/../.." "$BUNDLE_PARENT/.." "$BUNDLE_PARENT"; do
  if is_repo "$c"; then REPO="$(cd "$c" && pwd)"; break; fi
done
if [ -z "$REPO" ]; then
  alert "找不到 SPC 科研控制台的文件夹（可能被移动或删除了）。请到仓库的 desktop 文件夹里重新双击“制作桌面图标.command”。"
  exit 1
fi

# 2. Python：要求 3.10 以上并已装好 numpy
ok_python() { "$1" -c 'import sys, numpy; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; }
PY=""
for c in "$REPO/spc-lab/.venv/bin/python" \
         "$HOME/miniforge3/envs/research/bin/python" "$HOME/mambaforge/envs/research/bin/python" \
         "$HOME/miniconda3/envs/research/bin/python" "$HOME/anaconda3/envs/research/bin/python" \
         "/opt/homebrew/Caskroom/miniforge/base/envs/research/bin/python" \
         "/opt/miniconda3/envs/research/bin/python" "/opt/anaconda3/envs/research/bin/python"; do
  if [ -x "$c" ] && ok_python "$c"; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  # 不用 /usr/bin/python3：它通常是 3.9，没装开发者工具时还会弹出安装提示
  for c in python3.13 python3.12 python3.11 python3.10 /opt/homebrew/bin/python3 /usr/local/bin/python3 \
           /Library/Frameworks/Python.framework/Versions/3.1*/bin/python3; do
    p="$(command -v "$c" 2>/dev/null)"
    if [ -n "$p" ] && [ "$p" != "/usr/bin/python3" ] && ok_python "$p"; then PY="$p"; break; fi
  done
fi
if [ -z "$PY" ]; then
  alert "还没有准备好 Python 环境。请先双击仓库里的“安装 SPC 科研控制台.command”，装好后再打开本程序。"
  exit 1
fi

# 去掉旧版 macOS 从访达启动时附带的 -psn_… 参数
ARGS=()
for a in "$@"; do
  case "$a" in -psn_*) ;; *) ARGS+=("$a") ;; esac
done

cd "$REPO/spc-lab" || exit 1
echo "$(date '+%Y-%m-%d %H:%M:%S') 启动脚本：仓库 ${REPO}，Python $PY" >>"$LOG"

if "$PY" -c 'import webview' >/dev/null 2>&1; then
  # 装了 pywebview：独立窗口，关掉窗口程序就退出
  "$PY" "$REPO/desktop/app.py" ${ARGS[@]+"${ARGS[@]}"} >>"$LOG" 2>&1
  rc=$?
  # 10 表示 app.py 已经弹窗说明过原因；130/143 是正常的中断
  case "$rc" in 0|10|130|143) ;; *) alert "控制台意外退出了。详情见日志：$LOG" ;; esac
  exit 0
fi

# 没有 pywebview：控制台在后台运行、用浏览器打开；本 .app 随即退出，
# 这样以后再双击图标，会重新打开浏览器页面（控制台已在运行时不会重复启动）。
nohup "$PY" "$REPO/desktop/app.py" --browser ${ARGS[@]+"${ARGS[@]}"} >>"$LOG" 2>&1 </dev/null &
exit 0
