#!/bin/zsh
# 用 ChatGPT 重新导出的源码包更新 workbench/ 目录。
# 用法：scripts/update_workbench.sh 路径/SPC_Research_Studio_完整源码_日期.zip
# 之后用 git diff 审阅改动，再提交推送。被 .gitignore 排除的个人文件（hosting.json、user-profile.md）保留在本地。
set -euo pipefail

zip="${1:?请提供源码包 zip 路径}"
root="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

unzip -q "$zip" -d "$tmp"
src="$(find "$tmp" -maxdepth 2 -name package.json -exec dirname {} \; | head -1)"
[[ -n "$src" ]] || { echo "包中没有找到 package.json，确认这是工作台源码包" >&2; exit 1; }

# 同步内容；--delete 会删除新包中已不存在的文件，但保留本地个人文件与运行数据
rsync -a --delete \
  --exclude '.openai/hosting.json' \
  --exclude 'prompts/research-rules-source/references/user-profile.md' \
  --exclude '.local-runtime/' \
  --exclude 'node_modules/' \
  "$src/" "$root/workbench/"

cd "$root"
git status --short workbench/
echo "已更新 workbench/。请用 git diff workbench/ 审阅后提交。"
