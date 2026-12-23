#!/bin/bash
# 制作 macOS 程序“SPC 科研控制台.app”，放在 desktop/dist/ 里。
# 只用 macOS 自带的工具（bash、iconutil、plutil、codesign），不安装任何东西。
# 做好的 .app 里只有一个小启动脚本，它会调用这个仓库里的控制台，所以：
#   · 请先运行过一次仓库里的“安装 SPC 科研控制台.command”（准备好 Python 和 numpy）；
#   · 以后挪动了仓库文件夹，请重新运行本脚本。
# 可选环境变量：SPC_APP_OUT=输出目录（默认 desktop/dist）
set -u

DESKTOP_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$DESKTOP_DIR/.." && pwd)"
OUT_DIR="${SPC_APP_OUT:-$DESKTOP_DIR/dist}"
APP_NAME="SPC 科研控制台"
APP="$OUT_DIR/$APP_NAME.app"
EXE_NAME="spc-console"
BUNDLE_ID="local.spc-lab.console"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$REPO/spc-lab/spc_lab/__init__.py" 2>/dev/null | head -n 1)"
VERSION="${VERSION:-0.2.0}"

say() { echo; echo "==> $*"; }
fail() { echo; echo "制作失败：$*"; exit 1; }

[ -f "$DESKTOP_DIR/app.py" ] && [ -f "$DESKTOP_DIR/mac_launcher.sh" ] || fail "desktop 文件夹不完整"
[ -f "$REPO/spc-lab/spc_lab/studio/server.py" ] || fail "没有找到 spc-lab/spc_lab/studio/server.py"

say "制作 $APP_NAME.app（版本 ${VERSION}）"
echo "仓库位置：$REPO"

# 1. 用来生成图标的 Python（需要 numpy；没有也能做，只是没有自定义图标）
PY=""
for c in "$REPO/spc-lab/.venv/bin/python" python3.13 python3.12 python3.11 python3.10 \
         /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
  p="$(command -v "$c" 2>/dev/null)"
  # 跳过 /usr/bin/python3：没装开发者工具时，调用它会弹出安装提示
  if [ -n "$p" ] && [ "$p" != "/usr/bin/python3" ] && "$p" -c 'import sys, numpy; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
    PY="$p"; break
  fi
done
if [ ! -x "$REPO/spc-lab/.venv/bin/python" ]; then
  echo "提示：还没有 spc-lab/.venv。请先双击运行仓库里的“安装 SPC 科研控制台.command”，否则 .app 可能打不开。"
fi

# 2. .app 的目录结构
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" || fail "无法创建 $APP"

# 启动脚本（用 cat 复制，不带上原文件的扩展属性）
cat "$DESKTOP_DIR/mac_launcher.sh" > "$APP/Contents/MacOS/$EXE_NAME" || fail "无法写入启动脚本"
chmod 755 "$APP/Contents/MacOS/$EXE_NAME"
# 记下仓库位置（.app 被拖到“应用程序”后靠它找到控制台）
printf '%s\n' "$REPO" > "$APP/Contents/Resources/repo_path.txt"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>$APP_NAME</string>
  <key>CFBundleDisplayName</key><string>$APP_NAME</string>
  <key>CFBundleIdentifier</key><string>$BUNDLE_ID</string>
  <key>CFBundleExecutable</key><string>$EXE_NAME</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>CFBundleDevelopmentRegion</key><string>zh_CN</string>
  <key>LSMinimumSystemVersion</key><string>10.15</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.education</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSHumanReadableCopyright</key><string>本机运行的统计过程控制科研工具</string>
</dict>
</plist>
PLIST
printf 'APPL????' > "$APP/Contents/PkgInfo"

# 3. 图标：Python 画出各尺寸 PNG → iconutil 转成 .icns（没有 iconutil 就跳过）
if [ -n "$PY" ]; then
  TMP="$(mktemp -d 2>/dev/null || echo "$OUT_DIR/.icon-tmp")"
  ICONSET="$TMP/AppIcon.iconset"
  if "$PY" "$DESKTOP_DIR/make_icon.py" --iconset "$ICONSET" >/dev/null; then
    cp "$ICONSET/icon_512x512.png" "$APP/Contents/Resources/AppIcon.png"
    if command -v iconutil >/dev/null 2>&1; then
      if iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"; then
        echo "图标：已生成 AppIcon.icns"
      else
        echo "提示：iconutil 转换图标失败，程序将使用系统默认图标。"
      fi
    else
      echo "提示：这台电脑没有 iconutil（不是 macOS？），跳过 .icns 图标。"
    fi
  else
    echo "提示：图标生成失败，程序将使用系统默认图标。"
  fi
  rm -rf "$TMP"
else
  echo "提示：没有找到装了 numpy 的 Python，跳过自定义图标。"
fi

# 4. 检查 Info.plist 格式；做一个本机（ad-hoc）签名，让系统把它当成完整的程序包
if command -v plutil >/dev/null 2>&1; then
  plutil -lint "$APP/Contents/Info.plist" >/dev/null || fail "Info.plist 格式有误"
fi
if command -v codesign >/dev/null 2>&1; then
  codesign --force --sign - "$APP" >/dev/null 2>&1 || echo "提示：本机签名没有成功（不影响使用）。"
fi
touch "$APP"   # 让访达刷新图标

say "完成：$APP"
cat <<'TIP'
接下来：
  1. 在访达里把“SPC 科研控制台.app”拖到左侧的“应用程序”（或桌面），以后双击它就能打开控制台；
     也可以再把它拖到屏幕下方的程序坞（Dock）里。
  2. 第一次打开时，如果 macOS 提示“无法验证开发者”或“已损坏”：在访达里按住 Control 点按（右键）
     这个程序 → 选“打开” → 再点“打开”。只需要做一次。这是因为它是在你自己电脑上做的、
     没有经过苹果公证的程序，并不是程序有问题。
  3. 挪动了仓库文件夹后，请重新运行本脚本（或“制作桌面图标.command”），再拖一次。
TIP
