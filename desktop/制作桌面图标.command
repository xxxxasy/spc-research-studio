#!/bin/bash
# 双击运行：制作“SPC 科研控制台.app”，并可直接放进“应用程序”文件夹。
# 第一次运行如果 macOS 提示"无法验证开发者"，请在访达里右键本文件 → 打开。
cd -- "$(dirname -- "$0")" || exit 1

pause() { echo; read -r -p "按回车键关闭此窗口……" _; }
ask() { local a; read -r -p "$1 [Y/n] " a; [ -z "$a" ] || [ "$a" = "y" ] || [ "$a" = "Y" ]; }

if ! bash ./build_mac_app.sh; then
  echo; echo "没有做成。请把上面窗口里的内容复制下来，发给帮你维护控制台的人或 AI 助手看看原因。"
  pause; exit 1
fi

APP="$(pwd)/dist/SPC 科研控制台.app"
echo
if ask "要把它放进“应用程序”文件夹吗？（以后在启动台里也能找到）"; then
  DEST="/Applications"
  [ -w "$DEST" ] || DEST="$HOME/Applications"
  mkdir -p "$DEST"
  rm -rf "$DEST/SPC 科研控制台.app"
  if ditto "$APP" "$DEST/SPC 科研控制台.app"; then
    echo "已放到：$DEST/SPC 科研控制台.app"
    echo "第一次打开：在访达的“应用程序”里按住 Control 点按它 → 打开 → 打开。"
    open -R "$DEST/SPC 科研控制台.app"
  else
    echo "复制没有成功，请在打开的访达窗口里手动把它拖到“应用程序”。"
    open -R "$APP"
  fi
else
  open -R "$APP"   # 在访达里显示，方便拖到桌面或程序坞
fi
pause
