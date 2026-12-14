#!/bin/bash
# 双击运行：关掉在后台运行的 SPC 科研控制台（用浏览器打开时，控制台会在后台一直开着）。
# 关掉后，网页里还没保存的数据会丢失，请先在“报告/项目”页导出项目。
cd -- "$(dirname -- "$0")" || exit 1
PY=""
for c in ../spc-lab/.venv/bin/python /opt/homebrew/bin/python3 /usr/local/bin/python3; do
  if [ -x "$c" ]; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "没有找到 Python 环境；控制台大概没有在运行。"
else
  "$PY" app.py --stop
fi
echo; read -r -p "按回车键关闭此窗口……" _
