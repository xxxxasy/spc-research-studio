# 桌面版与在线演示站：打包说明（开发者用）

日常使用看 [README.md](README.md)。这里记录桌面版的结构、以后做独立安装包的路线、签名公证，以及在线演示站的规划。

## 1. 总体结构：一套代码，三种打开方式

```
spc_lab（计算引擎，Python + numpy）
  └─ spc_lab/studio/server.py（本机网页服务，只监听 127.0.0.1）
        └─ spc_lab/studio/static（网页界面，原生 JS）
打开方式：
  A. 浏览器：spc-lab/启动控制台.command / 启动控制台-Windows.bat（现有）
  B. 桌面程序：desktop/app.py（本文件夹）→ 独立窗口（pywebview）或默认浏览器
  C. 在线演示站（以后）：同一套界面 + 只读演示模式
```

界面和计算只写一份，桌面版只是“换一个外壳”。任何功能改进同时惠及三种方式。

## 2. 桌面启动器 `app.py` 的工作方式

1. 读取 `~/.spc-lab/desktop.json`（上次的端口和进程号）。如果那个端口或默认端口 8765 上已经有控制台在应答
   （首页能打开且服务名是 `SPCConsole`），就直接打开它，不再启动第二份。
2. 否则调用 `spc_lab.studio.server.make_server()`，按“上次端口 → 8765 → 随机空闲端口”的顺序绑定 127.0.0.1，
   载入示例数据，在后台线程里 `serve_forever()`，轮询首页直到应答（最多 15 秒）。
   固定端口的好处：浏览器里按网址保存的界面设置下次还在。
3. 如果能 `import webview`（pywebview），打开标题为“SPC 科研控制台”的独立窗口（1360×880，最小 960×640），
   窗口关闭即关闭服务并退出；否则用默认浏览器打开，进程留在后台，直到收到 Ctrl+C / SIGTERM
   （`app.py --stop` 就是按状态文件里的进程号发送 SIGTERM）。
4. 日志：`~/.spc-lab/desktop.log`（超过 1 MB 自动换新，保留上一份）。没有终端时（.app、pythonw）标准输出也写进日志，
   出错时用系统对话框（macOS 的 osascript、Windows 的 MessageBox）提示。
5. 设置 `SPC_LAB_HOME`（默认 `~/.spc-lab`）作为个人目录；工作目录切到 `spc-lab/`，与现有启动脚本一致。

不需要改动 `server.py`：它已有的 `make_server(port)` 足够启动器使用。

命令行选项：`--browser`（不用独立窗口）、`--server-only`（只开服务，调试用）、`--port N`、`--new`（不复用已运行的）、`--stop`。

## 3. Mac：`build_mac_app.sh` 做的 .app

- 只用系统自带工具：bash 3.2、`iconutil`（转 .icns）、`plutil`（检查 Info.plist）、`codesign --sign -`（本机签名，失败不影响使用）。
- `.app/Contents/MacOS/spc-console` 是 `mac_launcher.sh` 的副本：
  - 找仓库：环境变量 `SPC_LAB_REPO` → 制作时写入的 `Contents/Resources/repo_path.txt` → .app 仍在 `desktop/dist/` 时按相对位置找；
  - 找 Python（要求 3.10+ 且有 numpy）：`spc-lab/.venv` → conda 的 `research` 环境 → Homebrew / python.org 的 python3；
    不调用 `/usr/bin/python3`（通常是 3.9，没装开发者工具时还会弹安装提示）；
  - 有 pywebview：前台运行（窗口关了程序就退出）；没有：后台启动后 .app 立即退出，这样再次双击图标会重新打开浏览器页面。
- 图标：`make_icon.py` 用 numpy 画 10 个尺寸的 PNG（编码只用 zlib/struct），再用 `iconutil` 转成 `AppIcon.icns`。
- 局限：.app 依赖这个仓库和它的 `.venv`，挪动仓库后要重做；不能直接发给别人用（见第 4 节）。

## 4. 以后：自带 Python 的独立安装包（PyInstaller，尚未执行）

目的是让没有装 Python 的人也能下载即用。配置已写在 `pyinstaller.spec`，**目前没有运行过**。步骤：

1. 建一个单独的打包环境（不要用日常的 `.venv`）：`python3 -m venv ~/spc-build && ~/spc-build/bin/pip install numpy pyinstaller pywebview`
2. 先运行一次 `build_mac_app.sh`（得到图标），再：
   `cd desktop && ~/spc-build/bin/python -m PyInstaller pyinstaller.spec --noconfirm --distpath pyinstaller-dist --workpath pyinstaller-build`
3. 正式打包前要处理的代码点：
   - `samples.py` 用“源码目录往上三级/datasets/data”找示例数据，打包后应改为在 `sys.frozen` 时从 `sys._MEIPASS/datasets/data` 读取；
   - pywebview 窗口里的“打印报告”（`window.open` 新窗口）和文件下载要逐一验证；`app.py` 在 pywebview 支持时已打开 `ALLOW_DOWNLOADS`。
4. PyInstaller 只能给当前系统打包：Mac 版在 Mac 上打（Apple 芯片和 Intel 芯片各打一份，或用 universal2 的 Python），Windows 版在 Windows 上打。
   体积预计 60–120 MB（主要是 numpy）。

### 另一条路：Tauri

Tauri 用系统自带的网页引擎做窗口，外壳只有几 MB，界面可以原样复用；但 Python 计算部分要作为“附带程序（sidecar）”
另外打包（仍需 PyInstaller 之类），并且要装 Rust 工具链。适合以后需要自动更新、系统托盘、更像原生软件时再考虑。
Electron 也可行，但体积大（150 MB 以上），对本项目收益不大。

## 5. 签名与公证（分发给别人之前再做）

- **macOS**：在自己电脑上做的 .app 不带“隔离”标记，通常可以直接打开；从网上下载的未公证程序会被 Gatekeeper 拦下，
  用户需要右键 → 打开。要让别人双击即用，需要 Apple 开发者账号（年费），用 Developer ID 证书签名
  （`codesign --deep --options runtime --timestamp`），用 `xcrun notarytool submit … --wait` 提交公证，再 `xcrun stapler staple`。
  打包进去的 Python 和 numpy 动态库都要一并签名。
- **Windows**：未签名的 .exe 会触发 SmartScreen“Windows 已保护你的电脑”。代码签名证书（OV/EV）可以消除或减少提示；
  也可以先用 Inno Setup / MSIX 做安装包。
- 在决定对外分发之前，本地自用的版本不需要签名。

## 6. 在线演示站（规划，未实现）

目标：给同行或审稿人一个网址，不用安装就能看到控制台能做什么；完整功能仍以本地版为准。

- **同一套代码**：用环境变量（例如 `SPC_DEMO=1`）开启“演示模式”，界面和计算代码不分叉。
- **只读、无个人数据**：不提供上传和导入；只用公开的示例数据（NIST/SEMATECH 等）；关闭 AI 助手的密钥设置
  （或只用演示站自己的额度并限流）；不写任何文件；每个访问者的数据集互相隔离，定时清空。
- **限制计算量**：模拟次数、序列长度、扫描网格、Bootstrap 次数设上限，每个请求设超时，按来源限流；
  页面上注明“演示版已缩小计算规模，结果仅作演示”。
- **服务端改动**：现在 `server.py` 只接受本机 Host 并只监听 127.0.0.1，演示站需要一个单独的入口（放在反向代理后面、
  允许演示域名、加 HTTPS 和安全头），不要直接把本地版对外开放。
- **部署方式**：一个小容器（Python + numpy）放在任意云主机；或者以后研究用 Pyodide 把 numpy 计算放进浏览器里，做成纯静态网站。
- **入口**：演示站首页放“下载桌面版”按钮，链接到发布页。
