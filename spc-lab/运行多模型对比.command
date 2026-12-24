#!/bin/bash
# SPC 科研控制台：多模型对比实验（Mac 双击运行）
# 依次：准备 Python 环境 → 下载 7 份公开数据 → 输入密钥（屏幕上不显示，只在这个窗口里有效，不保存）
#       → 试算花费（不花钱）→ 你选择试跑两道题或正式运行（正式运行前还会再让你输入 yes 确认）。
# 运行期间用 macOS 自带的 caffeinate 防止电脑睡眠（窗口关掉就恢复正常）。
# 第一次运行如果 macOS 提示"无法验证开发者"，请在访达里右键本文件 → 打开。
cd -- "$(dirname -- "$0")" || exit 1

pause() { echo; read -r -p "按回车键关闭此窗口……" _; }
say() { echo; echo "==> $*"; }

SPC_DEPS=console   # 只需要 numpy
source ./_mac_python.sh
# 可选：能读取控制台存进“钥匙串”的密钥（装不上也没关系，可以在下面直接输入密钥）
"${PY[@]}" -c 'import keyring' 2>/dev/null || "${PY[@]}" -m pip install -q keyring >/dev/null 2>&1 || true

MM=("${PY[@]}" -m spc_lab.experiments.multimodel)
RESULTS="$HOME/spc-multimodel-results"

say "第 1 步：下载并校验公开数据（只需一次）"
"${MM[@]}" prepare-data --results "$RESULTS" || { echo "数据没有准备好：请检查网络后重新双击本文件。"; pause; exit 1; }

say "第 2 步：API 密钥"
echo "密钥只在这个窗口里有效，关掉窗口就没了；不会写进任何文件。"
echo "粘贴后按回车（屏幕上不会显示任何字符，这是正常的）；直接按回车表示用控制台“AI 助手”页里已保存的密钥。"
if [ -z "${ANTHROPIC_API_KEY:-}" ]; then
  read -r -s -p "Claude（Anthropic）的 API 密钥：" k; echo
  [ -n "$k" ] && export ANTHROPIC_API_KEY="$k"
fi
if [ -z "${DEEPSEEK_API_KEY:-}" ]; then
  read -r -s -p "DeepSeek 的 API 密钥：" k; echo
  [ -n "$k" ] && export DEEPSEEK_API_KEY="$k"
fi
unset k

say "第 3 步：试算（不发任何请求、不花钱）"
"${MM[@]}" run --dry-run --results "$RESULTS"

echo
echo "接下来："
echo "  输入 1 回车：试跑 2 道题、每个模型各 1 次（Claude 约 0.1–1.6 美元、DeepSeek 约 0.03–0.4 美元），检查密钥、Ollama 和网络都正常"
echo "  输入 2 回车：正式运行全部 552 次作答（有预算上限，超出前自动停止；中途关掉窗口，下次再双击会接着做）"
echo "  直接回车：退出"
read -r -p "你的选择：" choice
case "$choice" in
  1) caffeinate -i "${MM[@]}" run --results "$HOME/spc-multimodel-results-pilot" --tasks T01,T16 --reps 1 --max-calls 80
     open "$HOME/spc-multimodel-results-pilot" 2>/dev/null ;;
  2) caffeinate -i "${MM[@]}" run --results "$RESULTS"
     open "$RESULTS" 2>/dev/null ;;
  *) echo "没有运行。" ;;
esac
unset ANTHROPIC_API_KEY DEEPSEEK_API_KEY
pause
