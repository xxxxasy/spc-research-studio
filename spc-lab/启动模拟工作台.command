#!/bin/bash
# SPC 模拟工作台（Mac 双击运行）：现在会打开 SPC 科研控制台，和“启动控制台.command”相同
# 自动准备 Python 环境，启动本机网页服务并打开浏览器。用完关闭此窗口即可停止。
# 第一次运行如果 macOS 提示"无法验证开发者"，请在访达里右键本文件 → 打开。
cd -- "$(dirname -- "$0")" || exit 1

pause() { echo; read -r -p "按回车键关闭此窗口……" _; }
say() { echo; echo "==> $*"; }

SPC_DEPS=console   # 控制台只需要 numpy
source ./_mac_python.sh

say "启动 SPC 模拟工作台（只在本机运行，数据不会上传）"
"${PY[@]}" -m spc_lab.studio "$@" || { say "工作台没能启动，请把上面的内容复制给 Claude 看看原因。"; pause; }
