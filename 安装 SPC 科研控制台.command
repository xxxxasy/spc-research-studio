#!/bin/bash
# SPC 科研控制台：一键安装（Mac 双击运行）
# 做四件事：找到合适的 Python → 在 spc-lab/.venv 里装好 numpy → 运行快速自检 → 可选在桌面放一个启动图标。
# 不会改动系统里的 Python，也不需要管理员密码。卸载时删掉整个文件夹（和桌面图标）即可。
# 第一次运行如果 macOS 提示"无法验证开发者"，请在访达里右键本文件 → 打开。
cd -- "$(dirname -- "$0")/spc-lab" || exit 1

pause() { echo; read -r -p "按回车键关闭此窗口……" _; }
say() { echo; echo "==> $*"; }
ask() { local a; read -r -p "$1 [Y/n] " a; [ -z "$a" ] || [ "$a" = "y" ] || [ "$a" = "Y" ]; }

echo "SPC 科研控制台安装"
echo "安装位置：$(pwd)"

SPC_DEPS=console   # 控制台只需要 numpy；完整依赖由 一键自检.command 安装
source ./_mac_python.sh

say "快速自检（载入示例数据，画一张控制图，算一次过程能力）"
if ! "${PY[@]}" -m spc_lab.studio --check; then
  say "自检没有通过。请把上面窗口里的内容复制给 Claude，它可以帮你看原因。"
  pause; exit 1
fi

LAUNCHER="$(pwd)/启动控制台.command"
chmod +x "$LAUNCHER" 2>/dev/null
if [ -d "$HOME/Desktop" ] && ask "在桌面放一个“SPC 科研控制台”启动图标吗？"; then
  ICON="$HOME/Desktop/SPC 科研控制台.command"
  {
    echo '#!/bin/bash'
    echo '# 桌面启动图标：打开 SPC 科研控制台。删掉这个文件不影响控制台本身。'
    q=${LAUNCHER//\'/\'\\\'\'}   # 路径里的单引号转义
    echo "exec '$q' \"\$@\""
  } > "$ICON"
  chmod +x "$ICON"
  say "已放到桌面：SPC 科研控制台.command（双击即可打开；文件夹挪动位置后请重新运行安装）"
fi

say "安装完成。以后双击 spc-lab/启动控制台.command（或桌面图标）就能打开控制台。"
if ask "现在打开控制台吗？"; then
  exec "$LAUNCHER"
fi
pause
